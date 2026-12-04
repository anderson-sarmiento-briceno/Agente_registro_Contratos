"""Costo aproximado de las llamadas al modelo, en dólares (lo usan probar_modelo.py y el
chat de la terminal). Es una guía: el valor exacto es el de la factura del proveedor."""

from registro_contratos.agente.llm.tipos import Uso

# Precio en dólares por millón de tokens (entrada, salida), según la tarifa pública, para
# conversaciones de menos de 100 mil tokens. La caché se cobra aparte: leer cuesta 0,1 veces
# la entrada; escribir, 1,25 veces.
PRECIOS_POR_MILLON: dict[str, tuple[float, float]] = {"claude-haiku-5-5": (0.10, 0.50)}


def costo_aproximado(modelo: str, uso: Uso) -> float | None:
    """Costo en dólares de un uso, o None si no se conoce la tarifa del modelo."""
    if modelo not in PRECIOS_POR_MILLON:
        return None
    entrada, salida = PRECIOS_POR_MILLON[modelo]
    tokens_entrada = uso.entrada + 0.1 * uso.cache_leida + 1.25 * uso.cache_escrita
    return (tokens_entrada * entrada + uso.salida * salida) / 1_000_000


def texto_costo(modelo: str, uso: Uso) -> str:
    """"≈ US$0.00108", o "tarifa desconocida" si no se conoce la del modelo."""
    costo = costo_aproximado(modelo, uso)
    return f"≈ US${costo:.5f}" if costo is not None else "tarifa desconocida"
