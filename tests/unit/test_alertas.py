"""Pruebas del reporte de alertas (HU-6, Paso 9): cada regla, sus límites y la herramienta."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.alertas import (
    Alertas,
    ContratoEnAlerta,
    calcular_alertas,
    celda,
    dias,
    generar_reporte,
)
from registro_contratos.dominio.lectura import leer_maestro
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto

HOY = date(2026, 9, 3)


@pytest.fixture(scope="module")
def maestro() -> list[FilaMaestro]:
    """El maestro ORIGINAL de datos/ (8 contratos, antes de procesar el buzón)."""
    return leer_maestro(RAIZ_PROYECTO).datos


def _ids(contratos: list[ContratoEnAlerta]) -> list[str]:
    return [c.id_contrato for c in contratos]


# --- Las cinco reglas con el maestro original ----------------------------------------
def test_alertas_del_maestro_original(maestro: list[FilaMaestro], reglas: Reglas) -> None:
    alertas = calcular_alertas(maestro, HOY, reglas)
    assert _ids(alertas.vencen) == ["CT-2026-009", "CT-2026-004"]  # 27 y 42 días
    assert _ids(alertas.polizas_pendientes) == ["CT-2026-004"]
    assert alertas.registrados_desde_corte == []  # todo se registró antes del 2026-05-30
    assert _ids(alertas.vencidos) == ["CT-2025-018", "CT-2026-002"]
    assert alertas.sin_comercial == []
    assert alertas.vencen[0].dias_para_vencer == 27


def test_un_contrato_puede_salir_en_dos_secciones(
    maestro: list[FilaMaestro], reglas: Reglas
) -> None:
    alertas = calcular_alertas(maestro, HOY, reglas)
    # CT-2026-004 vence pronto Y tiene la póliza pendiente: son riesgos distintos.
    assert "CT-2026-004" in _ids(alertas.vencen)
    assert "CT-2026-004" in _ids(alertas.polizas_pendientes)


# --- Los límites de "vencen pronto" (CT-2026-009 vence el 2026-09-30) ---------------
@pytest.mark.parametrize(
    ("hoy", "vence", "vencido"),
    [
        (date(2026, 9, 30), True, False),  # vence hoy: 0 días, sigue vigente
        (date(2026, 8, 1), True, False),  # faltan exactamente 60 días
        (date(2026, 7, 31), False, False),  # faltan 61: todavía no alerta
        (date(2026, 10, 1), False, True),  # venció ayer
    ],
)
def test_limites_de_vencimiento(
    maestro: list[FilaMaestro], reglas: Reglas, hoy: date, vence: bool, vencido: bool
) -> None:
    alertas = calcular_alertas(maestro, hoy, reglas)
    assert ("CT-2026-009" in _ids(alertas.vencen)) is vence
    assert ("CT-2026-009" in _ids(alertas.vencidos)) is vencido


def test_el_umbral_de_dias_sale_de_las_reglas(maestro: list[FilaMaestro], reglas: Reglas) -> None:
    a_30_dias = reglas.model_copy(update={"dias_alerta_vencimiento": 30})
    alertas = calcular_alertas(maestro, HOY, a_30_dias)
    assert _ids(alertas.vencen) == ["CT-2026-009"]  # CT-2026-004 (42 días) ya no entra
    assert alertas.dias_alerta == 30


def test_la_fecha_de_corte_se_incluye(maestro: list[FilaMaestro], reglas: Reglas) -> None:
    corte = reglas.fecha_corte
    filas = [
        maestro[0].model_copy(update={"id_contrato": "CT-A", "fecha_registro": corte}),
        maestro[0].model_copy(
            update={"id_contrato": "CT-B", "fecha_registro": corte - timedelta(days=1)}
        ),
    ]
    assert _ids(calcular_alertas(filas, HOY, reglas).registrados_desde_corte) == ["CT-A"]


def test_poliza_vencida_tambien_es_pendiente(maestro: list[FilaMaestro], reglas: Reglas) -> None:
    fila = maestro[0].model_copy(update={"estado_poliza": "vencida"})  # requiere póliza
    assert _ids(calcular_alertas([fila], HOY, reglas).polizas_pendientes) == ["CT-2025-018"]


# --- El texto del reporte ------------------------------------------------------------
def test_celda_protege_la_tabla() -> None:
    assert celda("Andes | Cía\nS.A.") == "Andes \\| Cía S.A."
    assert celda("") == "—"


def test_dias_en_singular_y_plural() -> None:
    assert (dias(1), dias(27), dias(-56)) == ("1 día", "27 días", "56 días")


def test_un_reporte_sin_alertas_dice_ninguno(reglas: Reglas) -> None:
    texto = generar_reporte(calcular_alertas([], HOY, reglas))
    assert "Contratos en el maestro: **0**" in texto
    assert texto.count("Ninguno.") == 4 and texto.count("Ninguna.") == 1


def test_un_nombre_con_barra_no_rompe_la_tabla(maestro: list[FilaMaestro], reglas: Reglas) -> None:
    fila = maestro[0].model_copy(update={"cliente": "Delta | Filial"})
    texto = generar_reporte(calcular_alertas([fila], HOY, reglas))
    assert "| Delta \\| Filial |" in texto


# --- La herramienta ------------------------------------------------------------------
@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    return Contexto(raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out")


def _alertas(ctx: Contexto, **argumentos: object) -> Alertas:
    resultado = REGISTRO.ejecutar("contratos_alertas", argumentos, ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    assert resultado.data["guardado_en"] == "alertas.md"
    return Alertas.model_validate(resultado.data["alertas"])


def test_la_herramienta_escribe_el_reporte(ctx: Contexto) -> None:
    alertas = _alertas(ctx)
    assert alertas.hoy == HOY
    texto = ctx.ruta_out("alertas.md").read_text(encoding="utf-8")
    assert texto.startswith("# Alertas de contratos vigentes")


def test_hoy_se_puede_dar_como_argumento(ctx: Contexto) -> None:
    assert _alertas(ctx, hoy="2026-10-01").hoy == date(2026, 10, 1)


def test_una_fecha_mal_escrita_se_rechaza(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_alertas", {"hoy": "01/10/2026"}, ctx)
    assert resultado.error is not None and "AAAA-MM-DD" in resultado.error


def test_usa_lo_registrado_en_la_sesion(buzon_procesado: Contexto) -> None:
    alertas = _alertas(buzon_procesado)
    assert alertas.total_contratos == 11
    assert _ids(alertas.registrados_desde_corte) == ["CM-2026-03", "CT-2026-015", "CT-2026-016"]
    assert _ids(alertas.sin_comercial) == ["CM-2026-03"]


def test_no_cambia_el_maestro(buzon_procesado: Contexto) -> None:
    copia = buzon_procesado.ruta_out("sharepoint", "maestro-contratos.csv")
    antes = copia.read_bytes()
    _alertas(buzon_procesado)
    assert copia.read_bytes() == antes


def test_deja_su_linea_en_el_log(ctx: Contexto) -> None:
    _alertas(ctx)
    ultima = json.loads(ctx.ruta_log.read_text(encoding="utf-8").splitlines()[-1])
    assert ultima["resumen"] == (
        "hoy 2026-09-03; vencen: 2, pólizas: 1, registrados: 0, vencidos: 2, sin comercial: 0"
    )
