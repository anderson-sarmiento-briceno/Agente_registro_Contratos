"""Utilidades de texto compartidas por el dominio.

Más adelante se agregan aquí el "slug" del cliente y la similitud del objeto (Pasos 5 y 7).
"""

import unicodedata


def normalizar(texto: str) -> str:
    """Pasa el texto a MAYÚSCULAS y sin tildes, para comparar sin que importe cómo se
    escribió: "Otrosí", "OTROSÍ" y "otrosi" quedan todos como "OTROSI".

    Cómo quita las tildes: NFKD separa cada letra de su tilde ("í" → "i" + tilde) y luego
    se descartan las tildes sueltas (los caracteres "combinables"). La ñ también pierde su
    virgulilla ("AÑO" → "ANO"), lo que está bien para comparar, no para mostrar."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return sin_tildes.upper()
