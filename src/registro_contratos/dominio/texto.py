"""Utilidades de texto compartidas por el dominio: normalizar y comparar textos.
(El "slug" del cliente quedó en reglas.py porque usa los sufijos societarios.)
"""

import unicodedata

from rapidfuzz import fuzz


def normalizar(texto: str) -> str:
    """Pasa el texto a MAYÚSCULAS y sin tildes, para comparar sin que importe cómo se
    escribió: "Otrosí", "OTROSÍ" y "otrosi" quedan todos como "OTROSI".

    Cómo quita las tildes: NFKD separa cada letra de su tilde ("í" → "i" + tilde) y luego
    se descartan las tildes sueltas (los caracteres "combinables"). La ñ también pierde su
    virgulilla ("AÑO" → "ANO"), lo que está bien para comparar, no para mostrar."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return sin_tildes.upper()


def similitud(a: str, b: str) -> float:
    """Qué tan parecidos son dos textos, de 0 (nada) a 1 (iguales). Se usa para comparar
    el objeto de dos contratos (RN2).

    Se usa token_set_ratio de rapidfuzz: compara las PALABRAS, sin importar el orden ni
    las repetidas, y si todas las palabras de un texto están en el otro, da 1. Por eso
    "Mesa de servicio TI" y "mesa de servicio TI nivel 1" se parecen mucho. Antes se
    normalizan los dos (sin tildes ni mayúsculas) para que no cuenten como diferencia."""
    return fuzz.token_set_ratio(normalizar(a), normalizar(b)) / 100
