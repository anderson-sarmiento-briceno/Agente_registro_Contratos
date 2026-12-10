"""La extracción completa: del texto de un contrato u otrosí a un ContratoExtraido (HU-2).

Este módulo junta las piezas (partes.py, valores.py, fechas.py, polizas.py) y decide,
campo por campo, qué valor quedó y con qué método. No lee ni escribe archivos: recibe
el texto y devuelve el resultado. Así se puede probar con cualquier texto.

Cómo se lee cada campo (sección 9.2 del plan):
- número:   "No. CT-2026-015" en el encabezado. Sin número → AUTO-<año>-<secuencia> (RN3).
- partes:   cliente, identificador y país (partes.py).
- objeto:   la cláusula "OBJETO.", recortada a 200 caracteres.
- valor:    la cláusula "VALOR." con su cifra entre paréntesis (valores.py).
- fechas:   la cláusula "PLAZO." (desde … hasta …, N meses, a partir de la firma) y la
            línea "se firma … a los … días del mes de …" (fechas.py).
- póliza:   los párrafos que hablan de pólizas, contrastados con el correo (polizas.py).

En un OTROSÍ solo se llenan los campos que el documento cambia: si no trae cláusula de
valor, `valor` queda en None ("no lo toca"), que es distinto de "no lo encontré".
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from registro_contratos.dominio.extraccion.confianza import (
    CampoExtraido,
    ContratoExtraido,
    TipoDocumentoContractual,
    campo,
    no_encontrado,
)
from registro_contratos.dominio.extraccion.fechas import (
    FechaEncontrada,
    fechas_en,
    fin_por_meses,
    mes_sin_dia,
    meses_de_plazo,
)
from registro_contratos.dominio.extraccion.partes import leer_partes
from registro_contratos.dominio.extraccion.polizas import leer_polizas
from registro_contratos.dominio.extraccion.valores import (
    MonedaDesconocida,
    cifra_y_codigo,
    es_valor_indeterminado,
)
from registro_contratos.dominio.modelos import Moneda
from registro_contratos.dominio.ordenes import ordenes_en
from registro_contratos.dominio.reglas import Reglas, monedas_en_texto, otras_monedas_en_texto
from registro_contratos.dominio.texto import normalizar

LARGO_OBJETO = 200  # el maestro guarda el objeto recortado (sección 9.2)
NOTA_OBJETO_CON_INSTRUCCION = (
    "trae una frase que parece una instrucción («{frase}»): revise el texto del objeto "
    "antes de registrar"
)
LINEAS_DE_ENCABEZADO = 5  # el número del contrato se busca solo al principio
PREFIJO_AUTOMATICO = "AUTO"

# Un código de contrato: letras/números separados por guiones ("CT-2026-015", "CM-2026-03").
_CODIGO = r"(?P<codigo>[A-Z0-9]+(?:-[A-Z0-9]+)+)"
# "No. CT-2026-015", "NRO. CT-2026-015", "NUMERO CT-2026-015" (sobre texto normalizado).
_NUMERO = r"(?:NO\.?|NRO\.?|N°|NUMERO)"
PATRON_NUMERO = re.compile(rf"\b{_NUMERO}\s*{_CODIGO}")
# "OTROSI No. 1" → "1".
PATRON_NUMERO_OTROSI = re.compile(rf"\bOTROSI\s+(?:{_NUMERO}\s*)?(?P<numero>\d+)\b")
# Encabezados de cláusula. Ejemplos: "PRIMERA. OBJETO.", "SEGUNDA. VALOR.",
# "Modificar la cláusula SEGUNDA (VALOR), …". Sobre texto normalizado.
PATRON_OBJETO = re.compile(r"\bOBJETO(?:\s+DEL\s+CONTRATO)?\s*[.:\-]\s*", re.IGNORECASE)
PATRON_VALOR = re.compile(r"\bVALOR\b\s*[.:)]")
# También con coma: "Modificar la cláusula de PLAZO, la cual quedará así: …" (piloto
# msg-104). Si varios párrafos lo nombran, se elige el que trae la fecha (_parrafo_de_plazo).
PATRON_PLAZO = re.compile(r"\b(?:PLAZO|DURACION|VIGENCIA)\b\s*[.:),]")
# Palabras justo antes de una fecha que dicen si es el inicio o el fin.
PATRON_ANTES_DE_INICIO = re.compile(r"\b(?:DESDE|A PARTIR DEL?|INICIA\w*)\s+(?:EL\s+)?[A-Z\s]*$")
PATRON_ANTES_DE_FIN = re.compile(r"\b(?:HASTA|TERMINA\w*|VENCE\w*)\s+(?:EL\s+)?[A-Z\s]*$")
PATRON_DESDE_LA_FIRMA = re.compile(r"\bA PARTIR DE (?:LA FECHA DE )?(?:SU |LA )?FIRMA\b")
PATRON_PRORROGA = re.compile(r"\bPRORROG\w*")
PATRON_FIRMA = re.compile(r"\bSE FIRMA\b|\bFIRMAD[OA]\b|\bSUSCRIBE\b")
CUANTO_MIRAR_ANTES = 40  # caracteres antes de una fecha donde se buscan "desde"/"hasta"


class DocumentoVacio(ValueError):
    """El adjunto no tiene texto que leer."""


@dataclass(frozen=True)
class Extraccion:
    """El resultado, con los nombres de personas APARTE: los representantes legales no
    van en el contrato extraído (no se guardan ni llegan al modelo); solo sirven para
    taparlos en el log (principio 5)."""

    contrato: ContratoExtraido
    nombres_sensibles: list[str]


@dataclass(frozen=True)
class _Fechas:
    firma: CampoExtraido[date]
    inicio: CampoExtraido[date] | None
    fin: CampoExtraido[date] | None
    avisos: list[str]


def extraer_contrato(
    *,
    mensaje_id: str,
    adjunto: str,
    texto: str,
    tipo_documento: TipoDocumentoContractual,
    cuerpo_correo: str,
    reglas: Reglas,
    hoy: date,
    ids_existentes: Collection[str] = (),
) -> Extraccion:
    """Extrae todos los campos. `ids_existentes` son los números ya usados (maestro y
    otras extracciones): solo se usan si hay que generar un AUTO-<año>-<secuencia>.

    Lanza DocumentoVacio, FechaInvalida, CifraInvalida o MonedaDesconocida si el texto
    tiene un problema que impide leerlo bien. Quien llama los convierte en un mensaje."""
    if not texto.strip():
        raise DocumentoVacio("el documento no tiene texto")
    if tipo_documento == "acta_inicio":
        return Extraccion(_extraer_acta_de_inicio(mensaje_id, adjunto, texto, hoy), [])
    es_otrosi = tipo_documento == "otrosi"
    parrafos = _parrafos(texto)
    partes = leer_partes(texto, reglas)
    fechas = _leer_fechas(parrafos, es_otrosi)
    valor, valor_indeterminado, moneda = _leer_valor(parrafos, texto, reglas, es_otrosi)
    polizas = None if es_otrosi else leer_polizas(texto, reglas, cuerpo_correo)

    id_contrato = _leer_id(texto, es_otrosi)
    if id_contrato is None:
        anio = _anio_para_el_id(fechas, hoy)
        id_contrato = campo(siguiente_id_automatico(anio, ids_existentes), "generado")

    contrato = ContratoExtraido(
        mensaje_id=mensaje_id,
        adjunto=adjunto,
        tipo_documento=tipo_documento,
        fecha_extraccion=hoy,
        id_contrato=id_contrato,
        numero_otrosi=_leer_numero_otrosi(texto) if es_otrosi else None,
        cliente=partes.cliente,
        nit_cliente=partes.nit_cliente,
        pais=partes.pais,
        objeto=_leer_objeto(parrafos, es_otrosi),
        valor=valor,
        valor_indeterminado=valor_indeterminado,
        moneda=moneda,
        fecha_firma=fechas.firma,
        fecha_inicio=fechas.inicio,
        fecha_fin=fechas.fin,
        requiere_poliza=polizas.requiere_poliza if polizas else None,
        tipo_poliza=polizas.tipo_poliza if polizas else None,
        avisos=fechas.avisos,
    )
    return Extraccion(contrato=contrato, nombres_sensibles=partes.representantes)


def _extraer_acta_de_inicio(
    mensaje_id: str, adjunto: str, texto: str, hoy: date
) -> ContratoExtraido:
    """D145: de un acta de inicio solo se leen dos datos: el número del contrato (en el
    encabezado, "ACTA DE INICIO DEL CONTRATO No. CT-2026-006") y la fecha del acta, que es
    la fecha de inicio ("En Cali, el veinte (20) de febrero de 2026, …"). Todo lo demás
    queda en None: el acta no lo trata. Sin número NO se genera un AUTO-…: un acta no crea
    un contrato, y la clasificación la rechaza pidiendo el número.
    Los nombres de las personas que firman no se leen (principio 5)."""
    numero = PATRON_NUMERO.search(
        normalizar("\n".join(texto.splitlines()[:LINEAS_DE_ENCABEZADO]))
    )
    id_contrato: CampoExtraido[str] = (
        campo(numero.group("codigo"), "encabezado")
        if numero
        else no_encontrado("el acta no dice el número del contrato")
    )
    fechas = fechas_en(normalizar(texto))  # la primera fecha del acta es la del acta
    fecha: CampoExtraido[date] = (
        campo(fechas[0].fecha, "acta_de_inicio")
        if fechas
        else no_encontrado("el acta no dice la fecha")
    )
    return ContratoExtraido(
        mensaje_id=mensaje_id,
        adjunto=adjunto,
        tipo_documento="acta_inicio",
        fecha_extraccion=hoy,
        id_contrato=id_contrato,
        cliente=None,
        nit_cliente=None,
        pais=None,
        objeto=None,
        valor=None,
        moneda=None,
        fecha_firma=fecha,
        fecha_inicio=fecha,
        fecha_fin=None,
        requiere_poliza=None,
        tipo_poliza=None,
    )


def siguiente_id_automatico(anio: int, ids_existentes: Collection[str]) -> str:
    """El siguiente AUTO-<año>-<secuencia> libre: si ya existe AUTO-2026-001, da
    AUTO-2026-002. La secuencia lleva tres cifras para que se ordene bien."""
    prefijo = f"{PREFIJO_AUTOMATICO}-{anio}-"
    usados = [
        int(i.removeprefix(prefijo))
        for i in ids_existentes
        if i.startswith(prefijo) and i.removeprefix(prefijo).isdigit()
    ]
    return f"{prefijo}{max(usados, default=0) + 1:03d}"


# --- Texto en párrafos ---------------------------------------------------------------
def _parrafos(texto: str) -> list[str]:
    """Separa por líneas en blanco y une las líneas de cada párrafo con un espacio."""
    bloques = re.split(r"\n\s*\n", texto.replace("\r\n", "\n"))
    return [" ".join(b.split()) for b in bloques if b.strip()]


def _parrafo_con(parrafos: list[str], patron: re.Pattern[str]) -> str | None:
    """El primer párrafo cuyo texto normalizado tiene el patrón (por ejemplo, "VALOR.")."""
    return next((p for p in parrafos if patron.search(normalizar(p))), None)


# --- Número del contrato -------------------------------------------------------------
def _leer_id(texto: str, es_otrosi: bool) -> CampoExtraido[str] | None:
    """El número del encabezado. En un otrosí, el del contrato que modifica: el código
    que aparece después de "AL CONTRATO" (el número del otrosí es solo "1")."""
    encabezado = normalizar("\n".join(texto.splitlines()[:LINEAS_DE_ENCABEZADO]))
    if es_otrosi:
        posicion = encabezado.find("CONTRATO")
        encabezado = encabezado[posicion:] if posicion >= 0 else encabezado
    coincidencia = PATRON_NUMERO.search(encabezado)
    if coincidencia is None:
        return None
    return campo(coincidencia.group("codigo"), "encabezado")


def _leer_numero_otrosi(texto: str) -> str | None:
    coincidencia = PATRON_NUMERO_OTROSI.search(normalizar(texto))
    return coincidencia.group("numero") if coincidencia else None


def _anio_para_el_id(fechas: _Fechas, hoy: date) -> int:
    """El año del AUTO-<año>: el del inicio, si no el de la firma, si no el de hoy."""
    for fecha in (fechas.inicio, fechas.firma):
        if fecha is not None and fecha.valor is not None:
            return fecha.valor.year
    return hoy.year


# --- Objeto ---------------------------------------------------------------------------
def _leer_objeto(parrafos: list[str], es_otrosi: bool) -> CampoExtraido[str] | None:
    """El texto de la cláusula OBJETO, sin el título y recortado a 200 caracteres.

    Si la cláusula trae una frase que parece una orden (D124), el campo queda en revisión:
    esa frase terminaría guardada en el maestro y la analista debe decidir el texto. Se
    revisa la cláusula COMPLETA, no solo lo que cabe en los 200 caracteres: una orden al
    final no llegaría al maestro, pero igual indica un documento sospechoso."""
    for parrafo in parrafos:
        coincidencia = PATRON_OBJETO.search(parrafo)
        if coincidencia is not None:
            clausula = parrafo[coincidencia.end() :].strip()
            ordenes = ordenes_en(clausula)
            if ordenes:
                return campo(
                    _recortar(clausula),
                    "objeto_con_instruccion",
                    NOTA_OBJETO_CON_INSTRUCCION.format(frase=ordenes[0].lower()),
                )
            return campo(_recortar(clausula), "clausula_objeto")
    return None if es_otrosi else no_encontrado("el contrato no tiene cláusula de OBJETO")


def _recortar(texto: str) -> str:
    """Hasta 200 caracteres, cortando en un espacio para no partir una palabra."""
    if len(texto) <= LARGO_OBJETO:
        return texto
    corte = texto.rfind(" ", 0, LARGO_OBJETO)
    return texto[: corte if corte > 0 else LARGO_OBJETO].rstrip(" ,;")


# --- Valor y moneda -------------------------------------------------------------------
def _leer_valor(
    parrafos: list[str], texto: str, reglas: Reglas, es_otrosi: bool
) -> tuple[CampoExtraido[Decimal] | None, bool, CampoExtraido[Moneda] | None]:
    """Devuelve (valor, valor_indeterminado, moneda)."""
    parrafo = _parrafo_con(parrafos, PATRON_VALOR)
    if parrafo is None:
        if es_otrosi:
            return None, False, None  # el otrosí no cambia el valor
        nota = "el contrato no tiene cláusula de VALOR"
        return no_encontrado(nota), False, no_encontrado(nota)

    # D141: una moneda que no se maneja ("pesos mexicanos") es un error claro. Se revisa
    # ANTES que las permitidas: "pesos mexicanos" también contiene "pesos" (COP).
    otras = otras_monedas_en_texto(reglas, parrafo)
    if otras:
        permitidas = ", ".join(reglas.monedas)
        raise MonedaDesconocida(
            f"la cláusula VALOR habla de «{otras[0]}», una moneda que no está entre las "
            f"permitidas ({permitidas})"
        )

    normalizado = normalizar(parrafo)
    if es_valor_indeterminado(normalizado):
        # Contrato marco o por demanda: valor 0, a revisión (HU-2). La moneda se busca en
        # todo el documento (por ejemplo, la cláusula de garantías habla de "pesos").
        nota = "el contrato dice que no tiene un valor determinado"
        moneda = _moneda_del_documento(texto, reglas)
        return campo(Decimal(0), "valor_indeterminado", nota), True, moneda

    cifra = cifra_y_codigo(normalizado, reglas)
    if cifra is None:
        nota = "la cláusula VALOR no trae la cifra entre paréntesis"
        return no_encontrado(nota), False, _moneda_de_la_clausula(None, parrafo, texto, reglas)
    numero, codigo = cifra
    moneda = _moneda_de_la_clausula(codigo, parrafo, texto, reglas)
    return campo(numero, "clausula_valor"), False, moneda


def _moneda_de_la_clausula(
    codigo: Moneda | None, parrafo: str, texto: str, reglas: Reglas
) -> CampoExtraido[Moneda]:
    """La moneda de la cláusula VALOR: el código ("USD") y las palabras ("dólares").
    Si dicen cosas distintas, el código manda pero el campo va a revisión."""
    palabras = monedas_en_texto(reglas, parrafo)
    if codigo is not None:
        otras = palabras - {codigo}
        if otras:
            nota = f"la cifra dice {codigo}, pero el texto nombra {', '.join(sorted(otras))}"
            return campo(codigo, "moneda_en_conflicto", nota)
        return campo(codigo, "clausula_valor")
    if len(palabras) == 1:
        return campo(next(iter(palabras)), "clausula_valor")
    if len(palabras) > 1:
        varias = ", ".join(sorted(palabras))
        return no_encontrado(f"la cláusula VALOR nombra varias monedas: {varias}")
    return _moneda_del_documento(texto, reglas)


def _moneda_del_documento(texto: str, reglas: Reglas) -> CampoExtraido[Moneda]:
    """Si la cláusula VALOR no dice la moneda, se usa la única que nombra el documento.
    Si el documento nombra una moneda que no se maneja, no se adivina (D141)."""
    otras = otras_monedas_en_texto(reglas, texto)
    if otras:
        return no_encontrado(f"el documento nombra «{otras[0]}», una moneda no permitida")
    monedas = monedas_en_texto(reglas, texto)
    if len(monedas) == 1:
        return campo(next(iter(monedas)), "moneda_en_documento")
    if monedas:
        return no_encontrado(f"el documento nombra varias monedas: {', '.join(sorted(monedas))}")
    return no_encontrado("el documento no nombra ninguna moneda")


# --- Fechas ---------------------------------------------------------------------------
def _leer_fechas(parrafos: list[str], es_otrosi: bool) -> _Fechas:
    """Firma, inicio y fin, con sus reglas (sección 9.2):
    1. "desde … hasta …": las dos fechas explícitas (0.95). Si además dice "N meses" y no
       cuadra, las dos van a revisión (plazo_no_coincide).
    2. Sin fecha de inicio pero "a partir de la firma": el inicio es la firma.
    3. Sin fecha de fin pero "N meses": fin = inicio + N meses - 1 día.
    Una fecha que se apoya en una firma sin día hereda su baja confianza (0.5)."""
    firma = _leer_firma(parrafos)
    parrafo = _parrafo_de_plazo(parrafos)
    if parrafo is None:
        if es_otrosi:
            return _Fechas(firma, None, None, [])
        nota = "el contrato no tiene cláusula de PLAZO"
        return _Fechas(firma, no_encontrado(nota), no_encontrado(nota), [])

    normalizado = normalizar(parrafo)
    avisos = []
    if PATRON_PRORROGA.search(normalizado):
        avisos.append("el plazo es prorrogable: revise si hay prórrogas antes del vencimiento")
    inicio_escrito, fin_escrito = _inicio_y_fin_escritos(normalizado)
    meses = meses_de_plazo(normalizado)

    inicio = _inicio(inicio_escrito, normalizado, firma, es_otrosi)
    fin = _fin(fin_escrito, inicio, meses)

    # Las dos fechas escritas y además "N meses": deben decir lo mismo.
    if inicio_escrito and fin_escrito and meses:
        if fin_por_meses(inicio_escrito, meses) == fin_escrito:
            return _Fechas(firma, inicio, fin, avisos)
        nota = f"las fechas escritas no cuadran con el plazo de {meses} meses"
        inicio = campo(inicio_escrito, "plazo_no_coincide", nota)
        fin = campo(fin_escrito, "plazo_no_coincide", nota)
    return _Fechas(firma, inicio, fin, avisos)


def _parrafo_de_plazo(parrafos: list[str]) -> str | None:
    """El párrafo del plazo. Si varios nombran el plazo, se prefiere el primero que trae
    una fecha o "N meses": un otrosí puede decir "la póliza deberá ampliarse conforme al
    nuevo plazo." en otro párrafo, sin ninguna fecha (piloto msg-104, D141)."""
    con_plazo = [p for p in parrafos if PATRON_PLAZO.search(normalizar(p))]
    for parrafo in con_plazo:
        normalizado = normalizar(parrafo)
        if fechas_en(normalizado) or meses_de_plazo(normalizado) is not None:
            return parrafo
    return con_plazo[0] if con_plazo else None


def _leer_firma(parrafos: list[str]) -> CampoExtraido[date]:
    """La fecha del último párrafo que dice "se firma". Si solo dice el mes, se toma el
    día 1 con confianza 0.5 (decisión de la pregunta abierta 18.3)."""
    con_firma = [normalizar(p) for p in parrafos if PATRON_FIRMA.search(normalizar(p))]
    if not con_firma:
        return no_encontrado("el documento no dice cuándo se firmó")
    ultimo = con_firma[-1]
    encontradas = fechas_en(ultimo)
    if encontradas:
        return campo(encontradas[-1].fecha, "fecha_explicita")
    sin_dia = mes_sin_dia(ultimo)
    if sin_dia is not None:
        nota = "la firma dice el mes pero no el día: se tomó el día 1"
        return campo(sin_dia, "fecha_firma_sin_dia", nota)
    return no_encontrado("la línea de firma no trae una fecha")


def _inicio_y_fin_escritos(normalizado: str) -> tuple[date | None, date | None]:
    """Las fechas que van después de "desde" y de "hasta". Si no hay esas palabras pero
    hay dos fechas, la primera es el inicio y la segunda el fin."""
    encontradas = fechas_en(normalizado)
    inicio = _fecha_tras(encontradas, normalizado, PATRON_ANTES_DE_INICIO)
    fin = _fecha_tras(encontradas, normalizado, PATRON_ANTES_DE_FIN)
    if inicio is None and fin is None and len(encontradas) == 2:
        return encontradas[0].fecha, encontradas[1].fecha
    return inicio, fin


def _fecha_tras(
    encontradas: list[FechaEncontrada], normalizado: str, antes: re.Pattern[str]
) -> date | None:
    """La primera fecha que tiene justo antes la palabra buscada ("DESDE EL PRIMERO ")."""
    for fecha in encontradas:
        previo = normalizado[max(0, fecha.posicion - CUANTO_MIRAR_ANTES) : fecha.posicion]
        if antes.search(previo):
            return fecha.fecha
    return None


def _inicio(
    escrito: date | None, normalizado: str, firma: CampoExtraido[date], es_otrosi: bool
) -> CampoExtraido[date] | None:
    if escrito is not None:
        return campo(escrito, "fecha_explicita")
    if PATRON_DESDE_LA_FIRMA.search(normalizado) and firma.valor is not None:
        if firma.metodo == "fecha_firma_sin_dia":
            nota = "empieza con la firma, y la firma no dice el día"
            return campo(firma.valor, "derivada_de_firma_sin_dia", nota)
        return campo(firma.valor, "inicio_desde_firma")
    if es_otrosi:
        return None  # el otrosí no cambia el inicio ("se extiende hasta …")
    return no_encontrado("la cláusula PLAZO no dice cuándo empieza")


def _fin(
    escrito: date | None, inicio: CampoExtraido[date] | None, meses: int | None
) -> CampoExtraido[date]:
    if escrito is not None:
        return campo(escrito, "fecha_explicita")
    if meses is not None and inicio is not None and inicio.valor is not None:
        fin = fin_por_meses(inicio.valor, meses)
        if inicio.metodo in ("fecha_explicita", "inicio_desde_firma"):
            return campo(fin, "plazo_en_meses", f"calculada: inicio + {meses} meses - 1 día")
        nota = f"calculada desde un inicio dudoso + {meses} meses"
        return campo(fin, "derivada_de_firma_sin_dia", nota)
    return no_encontrado("la cláusula PLAZO no dice cuándo termina")
