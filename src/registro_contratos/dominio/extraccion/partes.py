"""Las partes del contrato: quién es el cliente, cuál es su identificador y de qué país es.

Un contrato empieza así:
    "Entre los suscritos, INDUSTRIAS DELTA S.A.S., identificada con NIT 890.900.111-4,
     con domicilio en Bogotá D.C., representada legalmente por …, y PERIFERIA IT GROUP
     S.A.S., identificada con NIT 900.123.456-7, …"

Cómo se lee:
1. Se buscan los identificadores (sigla + número) después de "Entre". Los dos primeros
   son las dos partes.
2. El nombre de cada parte es el texto que está justo antes de su identificador.
3. El cliente es la parte cuyo NIT NO es el de la empresa (config/reglas.yaml).
4. Su país sale del identificador (sigla y cantidad de dígitos) y de las ciudades que
   aparecen en su domicilio.
Los nombres de los representantes legales se recogen SOLO para taparlos en el log.
"""

import re
from dataclasses import dataclass, field

from registro_contratos.dominio.extraccion.confianza import (
    CampoExtraido,
    Metodo,
    campo,
    no_encontrado,
)
from registro_contratos.dominio.modelos import Pais
from registro_contratos.dominio.reglas import (
    Reglas,
    identificar_pais,
    paises_por_domicilio,
    slug_cliente,
    tiene_sufijo_societario,
)

# Cuánto texto después del identificador del cliente se mira buscando su domicilio, si el
# cliente es la segunda parte (si es la primera, se mira hasta el identificador siguiente).
LARGO_DOMICILIO = 300
PATRON_ENTRE = re.compile(r"\bentre\b", re.IGNORECASE)
# Lo que suele quedar entre el nombre y el identificador: ", identificada con".
PATRON_COLA_DEL_NOMBRE = re.compile(r"[\s,]*(?:identificad[ao]s?\s+con)?[\s,]*$", re.IGNORECASE)
# Lo que separa a una parte de lo anterior: "Entre los suscritos," o ", y".
PATRON_ANTES_DEL_NOMBRE = re.compile(
    r",\s+y\s+|\bentre\s+los\s+suscritos\s*,?\s*|\bentre\s+", re.IGNORECASE
)
# "representada legalmente por Mauricio Salgado Ríos": de dos a cinco palabras con mayúscula.
PATRON_REPRESENTANTE = re.compile(
    r"representad[ao]s?\s+(?:legalmente\s+)?por\s+"
    r"(?P<nombre>[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+){1,4})"
)
PATRON_LINEA_DE_FIRMA = re.compile(r"\bfirma|\bsuscribe", re.IGNORECASE)


@dataclass
class Partes:
    """Lo que se sabe del cliente después de leer las partes."""

    cliente: CampoExtraido[str]
    nit_cliente: CampoExtraido[str]
    pais: CampoExtraido[Pais]
    representantes: list[str] = field(default_factory=list)  # solo para enmascarar el log


@dataclass(frozen=True)
class _Parte:
    nombre: str
    sigla: str
    digitos: str  # sin puntos ni dígito de verificación
    inicio_identificador: int
    fin_identificador: int


def patron_identificador_con_grupos(reglas: Reglas) -> re.Pattern[str]:
    """Sigla + número, guardando cada uno: "NIT 890.900.111-4" → ("NIT", "890.900.111-4")."""
    siglas = "|".join(re.escape(s) for s in reglas.siglas_identificador)
    return re.compile(rf"\b(?P<sigla>{siglas})\b\D{{0,15}}?(?P<numero>\d[\d.\-]{{4,}}\d)")


def limpiar_identificador(numero: str) -> str:
    """Quita puntos y el dígito de verificación: "890.900.111-4" → "890900111".
    El dígito de verificación es el que va después del último guion, si es uno solo."""
    sin_verificacion = re.sub(r"-\d$", "", numero)
    return re.sub(r"[.\-]", "", sin_verificacion)


def leer_partes(texto: str, reglas: Reglas) -> Partes:
    """Encuentra al cliente, su identificador y su país."""
    representantes = [m.group("nombre") for m in PATRON_REPRESENTANTE.finditer(texto)]
    partes = _partes_en_clausula(texto, reglas)
    nit_empresa = reglas.empresa.nit

    if len(partes) < 2:
        cliente_firmas = _cliente_en_firmas(texto, reglas)
        sin_partes = "no se encontraron las dos partes (Entre … NIT/RUC/RTN)"
        cliente_campo: CampoExtraido[str] = (
            campo(cliente_firmas, "firmas") if cliente_firmas else no_encontrado(sin_partes)
        )
        return Partes(
            cliente=cliente_campo,
            nit_cliente=no_encontrado(sin_partes),
            pais=no_encontrado(sin_partes),
            representantes=representantes,
        )

    no_empresa = [p for p in partes[:2] if p.digitos != nit_empresa]
    metodo: Metodo
    nota: str | None
    if len(no_empresa) == 1:
        cliente, metodo, nota = no_empresa[0], "clausula_partes", None
    else:  # ninguna (o las dos) es la empresa: se toma la primera, pero en duda
        cliente, metodo = partes[0], "partes_ambiguas"
        nota = f"ninguna de las dos partes tiene el NIT de la empresa ({nit_empresa})"

    # Si el cliente es la primera parte, su domicilio llega hasta el identificador de la
    # segunda; si es la segunda, se miran los LARGO_DOMICILIO caracteres siguientes.
    if cliente is partes[0]:
        fin_domicilio = partes[1].inicio_identificador
    else:
        fin_domicilio = cliente.fin_identificador + LARGO_DOMICILIO
    domicilio = texto[cliente.fin_identificador : fin_domicilio]

    return Partes(
        cliente=campo(_nombre_como_en_firmas(texto, cliente.nombre, reglas), metodo, nota),
        nit_cliente=campo(cliente.digitos, metodo, nota),
        pais=_pais(reglas, cliente, domicilio),
        representantes=representantes,
    )


def _partes_en_clausula(texto: str, reglas: Reglas) -> list[_Parte]:
    """Las partes, en orden, a partir del "Entre"."""
    entre = PATRON_ENTRE.search(texto)
    if entre is None:
        return []
    partes = []
    desde = entre.start()
    for coincidencia in patron_identificador_con_grupos(reglas).finditer(texto, entre.end()):
        nombre = _nombre_antes_de(texto[desde : coincidencia.start()])
        if nombre:
            partes.append(
                _Parte(
                    nombre=nombre,
                    sigla=coincidencia.group("sigla"),
                    digitos=limpiar_identificador(coincidencia.group("numero")),
                    inicio_identificador=coincidencia.start(),
                    fin_identificador=coincidencia.end(),
                )
            )
        desde = coincidencia.end()
        if len(partes) == 2:
            break
    return partes


def _nombre_antes_de(segmento: str) -> str:
    """De "…EL CONTRATANTE, y PERIFERIA IT GROUP S.A.S., identificada con " saca
    "PERIFERIA IT GROUP S.A.S.": quita la cola y se queda con el último trozo."""
    sin_cola = PATRON_COLA_DEL_NOMBRE.sub("", segmento)
    trozos = [t.strip() for t in PATRON_ANTES_DEL_NOMBRE.split(sin_cola) if t.strip()]
    return trozos[-1] if trozos else ""


def _lineas_de_firma(texto: str) -> list[str]:
    """Los textos del bloque de firmas: las líneas después de "se firma", separadas en
    columnas (en el documento, las dos firmas van una al lado de la otra)."""
    lineas = texto.splitlines()
    con_firma = [i for i, linea in enumerate(lineas) if PATRON_LINEA_DE_FIRMA.search(linea)]
    if not con_firma:
        return []
    ultima = con_firma[-1]
    columnas: list[str] = []
    for linea in lineas[ultima + 1 :]:
        columnas.extend(c.strip() for c in re.split(r"\s{2,}", linea) if c.strip())
    return columnas


def _nombre_como_en_firmas(texto: str, nombre: str, reglas: Reglas) -> str:
    """En "Entre…" el nombre suele ir en MAYÚSCULAS; en las firmas, escrito normal
    ("Industrias Delta S.A.S."). Si las firmas traen el mismo nombre, se usa esa forma,
    que es como está en el maestro. Si no, se deja tal como aparece en "Entre…"."""
    buscado = slug_cliente(reglas, nombre)
    for columna in _lineas_de_firma(texto):
        if slug_cliente(reglas, columna) == buscado:
            return columna
    return nombre


def _cliente_en_firmas(texto: str, reglas: Reglas) -> str | None:
    """Si no hay cláusula de partes: una razón social en las firmas que no sea la empresa."""
    empresa = slug_cliente(reglas, reglas.empresa.nombre)
    for columna in _lineas_de_firma(texto):
        if tiene_sufijo_societario(reglas, columna) and slug_cliente(reglas, columna) != empresa:
            return columna
    return None


def _pais(reglas: Reglas, parte: _Parte, domicilio: str) -> CampoExtraido[Pais]:
    """El país con su confianza: alta si el identificador y la ciudad coinciden."""
    por_identificador = identificar_pais(reglas, parte.sigla, parte.digitos)
    por_domicilio = paises_por_domicilio(reglas, domicilio)
    if por_identificador and por_identificador in por_domicilio:
        return campo(por_identificador, "identificador_y_domicilio")
    if por_identificador and not por_domicilio:
        return campo(por_identificador, "solo_identificador")
    if por_identificador:
        otros = ", ".join(sorted(por_domicilio))
        return campo(
            por_identificador,
            "pais_en_conflicto",
            f"el identificador indica {por_identificador}, pero el domicilio indica {otros}",
        )
    if len(por_domicilio) == 1:
        return campo(next(iter(por_domicilio)), "solo_domicilio")
    return no_encontrado(
        f"el identificador {parte.sigla} no corresponde a ningún país de las reglas"
    )
