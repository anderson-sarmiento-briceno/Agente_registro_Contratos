"""Escritura segura de archivos.

El problema: si el programa se cae justo mientras escribe un archivo, el archivo queda a
medias (dañado). Para el maestro o una extracción eso sería grave.

La solución: se escribe primero un archivo temporal en la MISMA carpeta y, cuando está
completo, se reemplaza el original de un solo golpe con os.replace. Ese reemplazo es
"atómico": quien lea el archivo ve el viejo o el nuevo, nunca uno a medias.
Lo usan la extracción (Paso 6) y el registro en el maestro (Paso 8).
"""

import os
import tempfile
from pathlib import Path


def escribir_texto_seguro(ruta: Path, texto: str) -> None:
    """Escribe `texto` en `ruta` (UTF-8, fin de línea LF) sin dejarlo nunca a medias.
    Python no cambia los "\\n" al codificar, así que el archivo queda con LF."""
    escribir_bytes_seguro(ruta, texto.encode("utf-8"))


def escribir_bytes_seguro(ruta: Path, contenido: bytes) -> None:
    """Igual, con bytes: sirve para copiar un documento tal cual (Paso 8, archivo)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    # delete=False: el temporal no se borra al cerrarlo, porque luego se renombra.
    with tempfile.NamedTemporaryFile(
        "wb", dir=ruta.parent, suffix=".tmp", delete=False
    ) as temporal:
        temporal.write(contenido)
        temporal.flush()
        os.fsync(temporal.fileno())  # que quede en el disco, no solo en memoria
    try:
        os.replace(temporal.name, ruta)
    except OSError:
        Path(temporal.name).unlink(missing_ok=True)  # no dejar basura si falla
        raise
