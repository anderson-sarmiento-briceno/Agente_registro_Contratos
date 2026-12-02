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
"""

import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from registro_contratos.dominio.texto import normalizar

TipoDocumento = Literal["contrato", "otrosi", "otro"]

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

    if encabezado == "contrato":
        tiene_objeto = PATRON_OBJETO.search(normalizado) is not None
        if tiene_partes and tiene_objeto:
            return Deteccion(
                "contrato",
                "es un contrato: tiene encabezado de contrato, identifica a las partes "
                "y tiene cláusula de OBJETO",
            )
        return _otro(_faltantes((SIN_PARTES, tiene_partes), (SIN_OBJETO, tiene_objeto)))

    if encabezado == "otrosi":
        modifica = (
            PATRON_MODIFICA.search(normalizado) is not None
            and PATRON_CONTRATO.search(normalizado) is not None
        )
        if tiene_partes and modifica:
            return Deteccion(
                "otrosi",
                "es un otrosí: tiene encabezado de otrosí, identifica a las partes "
                "y modifica un contrato",
            )
        return _otro(_faltantes((SIN_PARTES, tiene_partes), (SIN_MODIFICACION, modifica)))

    return _otro([SIN_ENCABEZADO, *_faltantes((SIN_PARTES, tiene_partes))])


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
