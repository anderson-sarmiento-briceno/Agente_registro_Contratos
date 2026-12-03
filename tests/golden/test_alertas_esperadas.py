"""Prueba golden del reporte de alertas (Paso 9): con los 6 mensajes procesados y
hoy = 2026-09-03, out/alertas.md debe ser EXACTAMENTE el guardado en alertas_esperado.md.

Si se cambia a propósito la redacción de la plantilla o una regla, se revisa el reporte
nuevo a mano y se reemplaza el archivo esperado."""

from pathlib import Path

from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto

ESPERADO = Path(__file__).parent / "alertas_esperado.md"


def test_el_reporte_coincide_con_el_esperado(buzon_procesado: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_alertas", {}, buzon_procesado)
    assert resultado.ok, resultado.error
    obtenido = buzon_procesado.ruta_out("alertas.md").read_text(encoding="utf-8")
    assert obtenido == ESPERADO.read_text(encoding="utf-8")
