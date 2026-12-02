"""Dónde se guardan las extracciones: out/extracciones/<mensaje_id>.json.

Por qué se guardan (D3 del plan): las herramientas siguientes (validar, confirmar,
registrar) leen la extracción de aquí y NO la reciben del modelo. Así el modelo no puede
cambiar un valor entre un paso y otro.
"""

from pathlib import Path

from pydantic import ValidationError

from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido
from registro_contratos.dominio.validacion import describir_error_validacion

CARPETA_EXTRACCIONES = "extracciones"


class ExtraccionDanada(ValueError):
    """El archivo de una extracción existe, pero no se puede leer o no es válido."""


def ruta_extraccion(carpeta: Path, mensaje_id: str) -> Path:
    return carpeta / f"{mensaje_id}.json"


def guardar_extraccion(carpeta: Path, contrato: ContratoExtraido) -> Path:
    """Guarda (o reemplaza) la extracción del mensaje y devuelve la ruta."""
    ruta = ruta_extraccion(carpeta, contrato.mensaje_id)
    escribir_texto_seguro(ruta, contrato.model_dump_json(indent=2) + "\n")
    return ruta


def leer_extraccion(carpeta: Path, mensaje_id: str) -> ContratoExtraido | None:
    """La extracción guardada, o None si el mensaje aún no se ha extraído."""
    ruta = ruta_extraccion(carpeta, mensaje_id)
    if not ruta.exists():
        return None
    try:
        return ContratoExtraido.model_validate_json(ruta.read_bytes())
    except OSError as error:
        raise ExtraccionDanada(f"{ruta.name}: no se pudo leer ({type(error).__name__})") from error
    except ValidationError as error:
        detalle = "; ".join(describir_error_validacion(error))
        raise ExtraccionDanada(f"{ruta.name}: {detalle}") from error


def ids_en_extracciones(carpeta: Path, excepto: str | None = None) -> set[str]:
    """Los números de contrato de las extracciones guardadas (menos la de `excepto`).
    Sirven para no repetir un AUTO-<año>-<secuencia>. Una extracción dañada se salta:
    aquí solo se buscan números ya usados, y eso no debe detener una extracción nueva."""
    ids: set[str] = set()
    if not carpeta.is_dir():
        return ids
    for ruta in sorted(carpeta.glob("*.json")):
        if ruta.stem == excepto:
            continue
        try:
            contrato = leer_extraccion(carpeta, ruta.stem)
        except ExtraccionDanada:
            continue
        if contrato is not None and contrato.id_contrato.valor is not None:
            ids.add(contrato.id_contrato.valor)
    return ids
