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
from collections.abc import Sequence
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
)

from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.dominio.lectura import Lectura, Problema
from registro_contratos.dominio.modelos import Clasificacion, FechaIso, sin_claves_vacias
from registro_contratos.dominio.validacion import describir_error_validacion

ARCHIVO_PROCESADOS = "procesados.json"
NOMBRE_PARA_MOSTRAR = f"out/{ARCHIVO_PROCESADOS}"


class MensajeProcesado(BaseModel):
    """Qué se hizo con un mensaje y cuándo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clasificacion: Clasificacion
    fecha: FechaIso  # la fecha de referencia de la ejecución (RN8)
    id_contrato: str | None = None  # None si el mensaje no llegó al maestro (rechazado)
    # Solo si la analista lo descartó (D143): por qué. Si no, la clave no aparece.
    motivo: str | None = None

    @model_serializer(mode="wrap")
    def _sin_motivo_vacio(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """Los mensajes que no se descartaron quedan escritos exactamente como antes."""
        return sin_claves_vacias(handler(self), "motivo")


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


def marcar_procesado(
    ruta: Path,
    anteriores: Sequence[tuple[str, MensajeProcesado]],
    mensaje_id: str,
    procesado: MensajeProcesado,
) -> None:
    """Agrega (o reemplaza) la entrada del mensaje y reescribe el archivo de forma segura.
    `anteriores` es lo que ya devolvió leer_procesados (sin errores): quien llama ya lo
    leyó para saber si el mensaje estaba procesado, y así no se lee dos veces.
    Se ordena por mensaje_id para que el archivo siempre quede igual con los mismos datos."""
    todos = {**dict(anteriores), mensaje_id: procesado}
    contenido = {
        clave: todos[clave].model_dump(mode="json") for clave in sorted(todos)
    }
    escribir_texto_seguro(ruta, json.dumps(contenido, ensure_ascii=False, indent=2) + "\n")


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
