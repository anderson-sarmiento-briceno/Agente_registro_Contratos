"""Buscar contratos en el maestro (HU-7). Solo lee: nunca cambia nada.

Los filtros se combinan (todos deben cumplirse) y cada uno es opcional:
  - cliente: parte del nombre, sin importar tildes, mayúsculas ni puntos ("delta" o
    "industrias delta sas" encuentran "Industrias Delta S.A.S."), o el NIT si se
    escriben solo números;
  - pais, estado_poliza: igual a ese valor;
  - vence_antes_de: la fecha de fin es ANTERIOR a esa fecha (no la incluye).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from registro_contratos.dominio.modelos import EstadoPoliza, FilaMaestro, Pais
from registro_contratos.dominio.texto import normalizar


@dataclass(frozen=True)
class FiltroMaestro:
    cliente: str | None = None
    pais: Pais | None = None
    estado_poliza: EstadoPoliza | None = None
    vence_antes_de: date | None = None


def consultar(maestro: Sequence[FilaMaestro], filtro: FiltroMaestro) -> list[FilaMaestro]:
    """Las filas que cumplen el filtro, ordenadas por fecha de fin (lo que vence primero)."""
    filas = [fila for fila in maestro if _cumple(fila, filtro)]
    return sorted(filas, key=lambda fila: (fila.fecha_fin, fila.id_contrato))


def _cumple(fila: FilaMaestro, filtro: FiltroMaestro) -> bool:
    if filtro.cliente is not None and not _es_el_cliente(fila, filtro.cliente):
        return False
    if filtro.pais is not None and fila.pais != filtro.pais:
        return False
    if filtro.estado_poliza is not None and fila.estado_poliza != filtro.estado_poliza:
        return False
    return filtro.vence_antes_de is None or fila.fecha_fin < filtro.vence_antes_de


def _es_el_cliente(fila: FilaMaestro, buscado: str) -> bool:
    """Solo números → se compara el NIT completo. Si no → parte del nombre."""
    buscado = buscado.strip()
    if buscado.isdigit():
        return fila.nit_cliente == buscado
    return _comparable(buscado) in _comparable(fila.cliente)


def _comparable(texto: str) -> str:
    """Sin tildes, mayúsculas, puntos ni signos, con un espacio entre palabras:
    "Industrias Delta S.A.S." → "INDUSTRIAS DELTA SAS"."""
    sin_signos = re.sub(r"[^\w\s]", "", normalizar(texto))
    return " ".join(sin_signos.split())
