"""Decide qué tipo de documento es un adjunto, por su CONTENIDO (HU-1).

No se mira el nombre del archivo: un "contrato.txt" puede traer una cotización, y un
contrato puede llegar como "documento.txt". Lo que cuenta es lo que dice el texto.

Las tres señales que se buscan:
1. ENCABEZADO: una de las primeras líneas empieza con "CONTRATO" o con "OTROSÍ".
2. PARTES: después de "Entre" aparecen al menos dos identificadores tributarios
   (NIT, RUC o RTN con su número): el cliente y la empresa. Las siglas válidas vienen
   de config/reglas.yaml (sección paises), no están escritas en el código.
3. CONTENIDO: un contrato tiene cláusula de OBJETO; un otrosí dice que MODIFICA un contrato.

Si falta alguna, el documento es "otro" y se explica qué le faltó (RN4).

Ajustes del piloto (Paso 22, D141):
- BORRADOR: un contrato u otrosí que se declara borrador ("BORRADOR", "NO FIRMAR",
  "VERSIÓN PARA REVISIÓN" antes del título o en él) o que tiene la firma en blanco
  ("a los ___ días") NO está firmado: es "otro" con ese motivo. La regla de gobierno
  (punto 4) dice que se rechaza y se pide la versión firmada.
- ACTA: un acta de terminación o de liquidación se nombra como acta en el motivo. No
  cambia el maestro, pero la regla de gobierno pide enviarlas.
- ACTA DE INICIO (D145): si dice de qué contrato es, es "acta_inicio" y se procesa: su
  fecha se compara con la fecha de inicio del maestro.
- PÓLIZA (D144): se nombra como póliza; se lee junto con el contrato del mismo correo.
- OTRO PAÍS: si las partes se identifican con un identificador de un país que no está en
  reglas.yaml (RFC de México, RUT de Chile…), el motivo lo dice, en vez del genérico
  "no identifica a las partes".
"""

import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from registro_contratos.dominio.texto import normalizar

# "acta_inicio" (D145): un acta de inicio que dice de qué contrato es. Se procesa como un
# documento que revisa la fecha de inicio de un contrato que ya está en el maestro.
TipoDocumento = Literal["contrato", "otrosi", "acta_inicio", "otro"]

# Cuántas líneas (no vacías) del comienzo se revisan buscando el encabezado. No solo la
# primera: un documento real puede empezar con el nombre de la empresa o un membrete.
LINEAS_DE_ENCABEZADO = 5

# Todos los patrones trabajan sobre el texto normalizado: MAYÚSCULAS y sin tildes.
PATRON_ENCABEZADO = re.compile(r"^(CONTRATO|OTROSI)\b")
PATRON_ENTRE = re.compile(r"\bENTRE\b")
# La cláusula de objeto: "PRIMERA. OBJETO." o "OBJETO DEL CONTRATO:".
PATRON_OBJETO = re.compile(r"\bOBJETO\b(?:\s+DEL\s+CONTRATO)?\s*[.:\-]")
# Un otrosí dice que modifica (modificar, modifica, modificación…) un contrato.
PATRON_MODIFICA = re.compile(r"\bMODIFIC\w*")
PATRON_CONTRATO = re.compile(r"\bCONTRATO\b")

SIN_ENCABEZADO = "no tiene encabezado de contrato ni de otrosí"
SIN_PARTES = "no identifica a las partes (Entre … con NIT, RUC o RTN)"
SIN_OBJETO = "no tiene cláusula de OBJETO"
SIN_MODIFICACION = "no dice qué contrato modifica"

# D141 · Borrador: la marca va antes del encabezado o en su misma línea (un contrato
# firmado puede hablar de "el borrador del informe" en una cláusula, y eso no lo vuelve
# borrador).
PATRON_BORRADOR = re.compile(r"\bBORRADOR\b|\bNO FIRMAR\b|\bVERSION PARA REVISION\b")
# La firma en blanco: la línea de "se firma" con espacios para llenar ("a los ___ días").
PATRON_FIRMA_EN_BLANCO = re.compile(r"\bSE FIRMA\b[^\n]*_{3,}")
SIN_FIRMAR = (
    "es un borrador sin firmar ({senal}): se debe pedir la versión firmada "
    "(regla de gobierno, punto 4)"
)

# D141 · Acta: "ACTA DE INICIO", "ACTA DE TERMINACIÓN", "ACTA DE LIQUIDACIÓN"…
PATRON_ACTA = re.compile(r"^ACTA\b(?:\s+DE\s+(?P<clase>[A-Z]+))?")
ES_ACTA = (
    "es un acta{clase}, no un contrato ni un otrosí: no cambia el maestro; se archiva "
    "con el contrato que menciona"
)
# D145 · El acta de inicio sí se procesa: dice desde cuándo corre el contrato.
ES_ACTA_INICIO = (
    "es un acta de inicio: dice desde cuándo corre un contrato; se compara con la fecha "
    "de inicio del maestro"
)

# D144 · Póliza: "PÓLIZA DE SEGURO DE CUMPLIMIENTO No. …". No es un contrato, pero si llega
# con el contrato en el mismo correo, sirve para proponer la póliza como vigente.
PATRON_POLIZA = re.compile(r"^POLIZA\b")
ES_POLIZA = (
    "es una póliza de seguro, no un contrato ni un otrosí: se revisa con el contrato del "
    "mismo correo al registrarlo"
)

# D141 · Identificadores tributarios de países que NO están en reglas.yaml. Solo sirven
# para explicar el rechazo; el país se agrega en reglas.yaml (sección paises) cuando se
# empiece a trabajar con él.
IDENTIFICADORES_DE_OTROS_PAISES = ("RFC", "RUT", "CUIT", "RIF", "CNPJ", "NIF", "CIF", "EIN")
OTRO_PAIS = (
    "identifica a las partes con {siglas}, un identificador de un país que no está "
    "configurado en reglas.yaml (sección paises)"
)


@dataclass(frozen=True)
class Deteccion:
    """Qué es el documento y por qué se decidió así (en palabras simples)."""

    tipo: TipoDocumento
    motivo: str


def detectar_documento(texto: str, siglas: Sequence[str]) -> Deteccion:
    """Clasifica un texto como contrato, otrosí u otro documento, y explica por qué.
    `siglas` son los identificadores tributarios válidos (de reglas.yaml): NIT, RUC, RTN."""
    normalizado = normalizar(texto)
    encabezado = _tipo_de_encabezado(normalizado)
    tiene_partes = _identifica_a_las_partes(normalizado, patron_identificador(tuple(siglas)))
    sin_partes = SIN_PARTES if tiene_partes else _sin_partes(normalizado, siglas)

    if encabezado == "contrato":
        tiene_objeto = PATRON_OBJETO.search(normalizado) is not None
        if tiene_partes and tiene_objeto:
            return _si_esta_firmado(
                normalizado,
                Deteccion(
                    "contrato",
                    "es un contrato: tiene encabezado de contrato, identifica a las partes "
                    "y tiene cláusula de OBJETO",
                ),
            )
        return _otro(_faltantes((sin_partes, tiene_partes), (SIN_OBJETO, tiene_objeto)))

    if encabezado == "otrosi":
        modifica = (
            PATRON_MODIFICA.search(normalizado) is not None
            and PATRON_CONTRATO.search(normalizado) is not None
        )
        if tiene_partes and modifica:
            return _si_esta_firmado(
                normalizado,
                Deteccion(
                    "otrosi",
                    "es un otrosí: tiene encabezado de otrosí, identifica a las partes "
                    "y modifica un contrato",
                ),
            )
        return _otro(_faltantes((sin_partes, tiene_partes), (SIN_MODIFICACION, modifica)))

    acta = _clase_de_acta(normalizado)
    if acta == " de inicio" and PATRON_CONTRATO.search(normalizado):
        return _si_esta_firmado(normalizado, Deteccion("acta_inicio", ES_ACTA_INICIO))
    if acta is not None:
        return Deteccion("otro", ES_ACTA.format(clase=acta))
    if _es_poliza(normalizado):
        return Deteccion("otro", ES_POLIZA)
    return _otro([SIN_ENCABEZADO, *_faltantes((sin_partes, tiene_partes))])


def _si_esta_firmado(normalizado: str, deteccion: Deteccion) -> Deteccion:
    """D141: un contrato u otrosí que es un borrador, o que tiene la firma en blanco, no
    está firmado: es "otro" y el motivo dice por qué. Si está firmado, se deja igual."""
    # La marca se busca ANTES del encabezado ("BORRADOR" arriba del título) o en la misma
    # línea del encabezado. No más abajo: la cláusula OBJETO puede decir "borrador del
    # informe" en un contrato firmado.
    lineas = [linea.strip() for linea in normalizado.splitlines() if linea.strip()]
    hasta = next(
        (
            i
            for i, linea in enumerate(lineas[:LINEAS_DE_ENCABEZADO])
            if PATRON_ENCABEZADO.match(linea)
        ),
        0,
    )
    marca = PATRON_BORRADOR.search("\n".join(lineas[: hasta + 1]))
    if marca is not None:
        return Deteccion("otro", SIN_FIRMAR.format(senal=f"dice «{marca.group(0).lower()}»"))
    if PATRON_FIRMA_EN_BLANCO.search(normalizado):
        return Deteccion("otro", SIN_FIRMAR.format(senal="la línea de firma está en blanco"))
    return deteccion


def _clase_de_acta(normalizado: str) -> str | None:
    """D141: " de inicio" si una de las primeras líneas empieza con "ACTA DE INICIO";
    "" si solo dice "ACTA"; None si no es un acta."""
    lineas = [linea.strip() for linea in normalizado.splitlines() if linea.strip()]
    for linea in lineas[:LINEAS_DE_ENCABEZADO]:
        coincidencia = PATRON_ACTA.match(linea)
        if coincidencia:
            clase = coincidencia.group("clase")
            return f" de {clase.lower()}" if clase else ""
    return None


def _es_poliza(normalizado: str) -> bool:
    """D144: una de las primeras líneas empieza con "POLIZA" (la lee polizas_adjuntas.py)."""
    lineas = [linea.strip() for linea in normalizado.splitlines() if linea.strip()]
    return any(PATRON_POLIZA.match(linea) for linea in lineas[:LINEAS_DE_ENCABEZADO])


def _sin_partes(normalizado: str, siglas: Sequence[str]) -> str:
    """El motivo cuando no se identifican las partes. Si después de "ENTRE" aparece un
    identificador de un país no configurado (RFC, RUT…), se dice eso (D141)."""
    configuradas = {normalizar(s) for s in siglas}
    entre = PATRON_ENTRE.search(normalizado)
    if entre is None:
        return SIN_PARTES
    resto = normalizado[entre.end() :]
    otras = [
        sigla
        for sigla in IDENTIFICADORES_DE_OTROS_PAISES
        if sigla not in configuradas and re.search(rf"\b{sigla}\b", resto)
    ]
    return OTRO_PAIS.format(siglas=", ".join(otras)) if otras else SIN_PARTES


def _tipo_de_encabezado(normalizado: str) -> Literal["contrato", "otrosi"] | None:
    """Busca "CONTRATO…" u "OTROSI…" al comienzo de una de las primeras líneas."""
    lineas = [linea.strip() for linea in normalizado.splitlines() if linea.strip()]
    for linea in lineas[:LINEAS_DE_ENCABEZADO]:
        coincidencia = PATRON_ENCABEZADO.match(linea)
        if coincidencia:
            return "contrato" if coincidencia.group(1) == "CONTRATO" else "otrosi"
    return None


@functools.cache
def patron_identificador(siglas: tuple[str, ...]) -> re.Pattern[str]:
    """Un identificador con su número: "NIT 890.900.111-4", "RUC 1790012345001", "NIT No. 800…".
    Entre la sigla y el número se permiten hasta 15 caracteres que no sean dígitos ("No. ").
    Se arma una vez por cada lista de siglas y se guarda (functools.cache)."""
    alternativas = "|".join(re.escape(normalizar(sigla)) for sigla in siglas)
    return re.compile(rf"\b(?:{alternativas})\b\D{{0,15}}\d[\d.\-]{{5,}}")


def _identifica_a_las_partes(normalizado: str, identificador: re.Pattern[str]) -> bool:
    """True si después de "ENTRE" hay al menos dos identificadores (las dos partes)."""
    entre = PATRON_ENTRE.search(normalizado)
    if entre is None:
        return False
    return len(identificador.findall(normalizado, entre.end())) >= 2


def _faltantes(*revisiones: tuple[str, bool]) -> list[str]:
    """De pares (qué falta, ¿se cumple?), devuelve los mensajes de lo que NO se cumple."""
    return [mensaje for mensaje, se_cumple in revisiones if not se_cumple]


def _otro(faltan: list[str]) -> Deteccion:
    return Deteccion("otro", "no es un contrato ni un otrosí: " + "; ".join(faltan))
