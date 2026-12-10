"""Pruebas de la consulta del maestro (HU-7, Paso 9)."""

from datetime import date
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.consulta import FiltroMaestro, consultar
from registro_contratos.dominio.lectura import leer_maestro
from registro_contratos.dominio.maestro import escribir_maestro
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.herramientas.base import REGISTRO, Json
from registro_contratos.herramientas.contexto import Contexto

HOY = date(2026, 9, 3)


@pytest.fixture(scope="module")
def maestro() -> list[FilaMaestro]:
    return leer_maestro(RAIZ_PROYECTO).datos


def _ids(filas: list[FilaMaestro]) -> list[str]:
    return [fila.id_contrato for fila in filas]


# --- Los filtros ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cliente", "esperados"),
    [
        ("delta", ["CT-2025-018"]),
        ("Industrias Delta SAS", ["CT-2025-018"]),  # sin puntos
        ("clinica", ["CT-2026-012"]),  # sin tilde
        ("890900111", ["CT-2025-018"]),  # el NIT
        ("8909", []),  # un NIT se compara completo, no por partes
        ("Acme", []),
    ],
)
def test_filtrar_por_cliente(
    maestro: list[FilaMaestro], cliente: str, esperados: list[str]
) -> None:
    assert _ids(consultar(maestro, FiltroMaestro(cliente=cliente))) == esperados


def test_filtrar_por_pais_y_estado(maestro: list[FilaMaestro]) -> None:
    assert _ids(consultar(maestro, FiltroMaestro(pais="PE"))) == ["CT-2026-011"]
    assert _ids(consultar(maestro, FiltroMaestro(estado_poliza="pendiente"))) == ["CT-2026-004"]


def test_vence_antes_de_no_incluye_ese_dia(maestro: list[FilaMaestro]) -> None:
    # CT-2026-009 vence justo el 2026-09-30: "antes de" no lo incluye.
    filas = consultar(maestro, FiltroMaestro(vence_antes_de=date(2026, 9, 30)))
    assert _ids(filas) == ["CT-2025-018", "CT-2026-002"]


def test_los_filtros_se_combinan(maestro: list[FilaMaestro]) -> None:
    filtro = FiltroMaestro(cliente="S.A.S.", vence_antes_de=date(2026, 12, 31))
    assert _ids(consultar(maestro, filtro)) == ["CT-2025-018", "CT-2026-002"]


def test_sin_filtros_trae_todo_ordenado_por_vencimiento(maestro: list[FilaMaestro]) -> None:
    filas = consultar(maestro, FiltroMaestro())
    assert len(filas) == 8
    assert [f.fecha_fin for f in filas] == sorted(f.fecha_fin for f in filas)


# --- La herramienta ------------------------------------------------------------------
@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    return Contexto(raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out")


def _consultar(ctx: Contexto, **argumentos: object) -> Json:
    resultado = REGISTRO.ejecutar("contratos_consultar_maestro", argumentos, ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


def test_devuelve_filas_resumidas(ctx: Contexto) -> None:
    datos = _consultar(ctx, cliente="minera")
    assert datos["total"] == 1
    contratos = datos["contratos"]
    assert isinstance(contratos, list) and isinstance(contratos[0], dict)
    assert list(contratos[0]) == [
        "id_contrato",
        "cliente",
        "pais",
        "objeto",
        "valor",
        "moneda",
        "fecha_inicio",
        "fecha_fin",
        "requiere_poliza",
        "estado_poliza",
        "comercial",
    ]  # sin la ruta del documento, la fuente ni la fecha de registro


def test_ve_lo_registrado_en_la_sesion(buzon_procesado: Contexto) -> None:
    datos = _consultar(buzon_procesado, cliente="delta")
    contratos = datos["contratos"]
    assert isinstance(contratos, list)
    assert [c["id_contrato"] for c in contratos if isinstance(c, dict)] == [
        "CT-2025-018",
        "CT-2026-015",
    ]


def test_devuelve_maximo_50_y_avisa(ctx: Contexto, maestro: list[FilaMaestro]) -> None:
    muchas = [
        maestro[0].model_copy(update={"id_contrato": f"CT-2026-{numero:03d}"})
        for numero in range(100, 160)
    ]
    escribir_maestro(ctx.ruta_out("sharepoint", "maestro-contratos.csv"), muchas)
    datos = _consultar(ctx)
    contratos = datos["contratos"]
    assert datos["total"] == 60 and isinstance(contratos, list) and len(contratos) == 50
    assert datos["avisos"] == [
        "hay 10 contratos más que cumplen el filtro; afine la búsqueda para verlos"
    ]


@pytest.mark.parametrize(
    "argumentos",
    [
        {"pais": "MX"},
        {"estado_poliza": "activa"},
        {"vence_antes_de": "30/09/2026"},
        {"cliente": ""},
        {"nit": "890900111"},  # un argumento que no existe
    ],
)
def test_argumentos_invalidos_se_rechazan(ctx: Contexto, argumentos: dict[str, object]) -> None:
    resultado = REGISTRO.ejecutar("contratos_consultar_maestro", argumentos, ctx)
    assert resultado.error is not None
    assert resultado.error.startswith("argumentos no válidos para contratos_consultar_maestro")


def test_las_ocho_herramientas_estan_registradas() -> None:
    """Las 7 del plan y contratos_descartar (D143, Paso 22)."""
    assert [h.nombre for h in REGISTRO.todas()] == [
        "contratos_leer_buzon",
        "contratos_extraer",
        "contratos_validar",
        "contratos_confirmar_campo",
        "contratos_registrar",
        "contratos_descartar",
        "contratos_alertas",
        "contratos_consultar_maestro",
    ]
