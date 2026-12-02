"""Mensajes de error de validación en español.

Pydantic explica sus errores en inglés y con términos técnicos ("Input should be a valid
date"). Aquí se traducen a frases cortas para la analista o el dueño del dato:
    "valor: el valor «265.000.000» debe ser un número sin separadores de miles"

Está en su propio archivo porque lo usan varias partes (lectura de datos, reglas,
procesados, herramientas) y así ninguna depende de otra solo por esto.
"""

from pydantic import ValidationError
from pydantic_core import ErrorDetails


def describir_error_validacion(error: ValidationError) -> list[str]:
    """Una frase en español por cada campo que falló."""
    return [_describir_detalle(detalle) for detalle in error.errors(include_url=False)]


def _describir_detalle(detalle: ErrorDetails) -> str:
    # "loc" dice dónde está el campo: ("paises", "CO", "digitos_min") → "paises.CO.digitos_min"
    campo = ".".join(str(parte) for parte in detalle["loc"])
    tipo = detalle["type"]
    ctx = detalle.get("ctx", {})
    entrada = detalle["input"]
    if tipo == "value_error":  # nuestros propios validadores: el mensaje ya está en español
        texto = str(ctx.get("error", detalle["msg"]))
    elif tipo == "missing":
        texto = "falta este campo"
    elif tipo == "extra_forbidden":
        texto = "este campo no está en el esquema"
    elif tipo == "literal_error":
        permitidos = str(ctx.get("expected", "")).replace(" or ", " o ")
        texto = f"«{entrada}» no es un valor permitido (se espera {permitidos})"
    elif tipo == "string_too_short":
        texto = "no puede estar vacío"
    elif tipo == "too_short":
        texto = "no puede estar vacía"
    elif tipo == "string_too_long":
        texto = f"tiene {len(str(entrada))} caracteres y el máximo es {ctx.get('max_length')}"
    elif tipo == "string_pattern_mismatch":
        texto = f"«{entrada}» no tiene el formato esperado"
    elif tipo == "greater_than_equal":
        texto = f"«{entrada}» debe ser mayor o igual a {_numero(ctx.get('ge'))}"
    elif tipo == "greater_than":
        texto = f"«{entrada}» debe ser mayor que {_numero(ctx.get('gt'))}"
    elif tipo == "less_than_equal":
        texto = f"«{entrada}» debe ser menor o igual a {_numero(ctx.get('le'))}"
    elif tipo == "less_than":
        texto = f"«{entrada}» debe ser menor que {_numero(ctx.get('lt'))}"
    elif tipo.startswith("date"):
        texto = f"«{entrada}» no es una fecha válida"
    elif tipo == "timezone_aware":
        texto = f"«{entrada}» debe incluir la zona horaria (por ejemplo -05:00)"
    elif tipo.startswith(("decimal", "int_", "float_")):
        texto = f"«{entrada}» no es un número válido"
    elif tipo == "string_type":
        texto = "debe ser texto"
    elif tipo == "list_type":
        texto = "debe ser una lista"
    elif tipo == "dict_type":
        texto = "debe ser una sección con claves y valores"
    elif tipo == "model_type":
        texto = "debe ser un objeto con sus campos"
    else:  # un caso que no traducimos todavía: se deja el mensaje original
        texto = detalle["msg"]
    return f"{campo}: {texto}" if campo else texto


def _numero(valor: object) -> str:
    """Un límite para mostrar: 1.0 se muestra "1" (más natural para una persona)."""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor)
