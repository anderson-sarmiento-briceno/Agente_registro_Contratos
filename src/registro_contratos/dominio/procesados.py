"""Los mensajes ya procesados (out/procesados.json).

Sirve para saber qué falta: un mensaje que ya está aquí no vuelve a aparecer como
pendiente. Lo LEE el Paso 4 (leer el buzón) y lo ESCRIBE el Paso 8 (registrar).

Formato del archivo (un objeto con una entrada por mensaje):

    {
      "msg-001": {"clasificacion": "nuevo", "fecha": "2026-09-03", "id_contrato": "CT-2026-015"},
      "msg-005": {"clasificacion": "rechazado", "fecha": "2026-09-03", "id_contrato": null}
    }

Por qué un objeto y no una lista: así es imposible que el mismo mensaje aparezca dos
veces, y registrar dos veces el mismo mensaje no duplica nada (HU-5).
"""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from registro_contratos.dominio.lectura import Lectura, Problema
from registro_contratos.dominio.modelos import Clasificacion, FechaIso
from registro_contratos.dominio.validacion import describir_error_validacion

ARCHIVO_PROCESADOS = "procesados.json"
NOMBRE_PARA_MOSTRAR = f"out/{ARCHIVO_PROCESADOS}"


class MensajeProcesado(BaseModel):
    """Qué se hizo con un mensaje y cuándo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clasificacion: Clasificacion
    fecha: FechaIso  # la fecha de referencia de la ejecución (RN8)
    id_contrato: str | None = None  # None si el mensaje no llegó al maestro (rechazado)


def leer_procesados(ruta: Path) -> Lectura[tuple[str, MensajeProcesado]]:
    """Lee out/procesados.json y devuelve pares (mensaje_id, qué se hizo).

    - Si el archivo no existe todavía, no hay nada procesado (lo normal la primera vez).
    - Si existe pero está dañado, es un ERROR: sin él no se sabe qué mensajes faltan,
      y adivinar podría procesar algo dos veces."""
    lectura: Lectura[tuple[str, MensajeProcesado]] = Lectura()
    if not ruta.exists():
        return lectura
    try:
        contenido = _cargar_json(ruta)
    except ValueError as error:
        lectura.problemas.append(Problema("error", NOMBRE_PARA_MOSTRAR, str(error)))
        return lectura
    if not isinstance(contenido, dict):
        lectura.problemas.append(
            Problema("error", NOMBRE_PARA_MOSTRAR, "debe ser un objeto {mensaje_id: {...}}")
        )
        return lectura
    for mensaje_id, datos in contenido.items():
        try:
            lectura.datos.append((str(mensaje_id), MensajeProcesado.model_validate(datos)))
        except ValidationError as error:
            for texto in describir_error_validacion(error):
                lectura.problemas.append(
                    Problema("error", NOMBRE_PARA_MOSTRAR, f"{mensaje_id}, {texto}")
                )
    return lectura


def _cargar_json(ruta: Path) -> object:
    """Lee el JSON o lanza ValueError con un mensaje claro en español."""
    try:
        texto = ruta.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"no se pudo leer ({type(error).__name__})") from error
    try:
        contenido: object = json.loads(texto)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"no es un JSON válido (línea {error.lineno}, columna {error.colno})"
        ) from error
    return contenido
