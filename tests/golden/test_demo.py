"""Pruebas golden de la demostración completa (Paso 10): el buzón de ejemplo, procesado
sin modelo y con fecha fija, debe dejar EXACTAMENTE los archivos de tests/golden/demo/.

Si un cambio a propósito modifica el resultado (una regla, la plantilla, un campo nuevo
del historial), se corre `uv run python scripts/demo.py`, se revisa a mano out/demo/ y
solo entonces se copian los archivos nuevos aquí. No hay actualización automática: así
nadie acepta un error sin mirarlo."""

from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import ResultadoDemo, contexto_de_demo, procesar_buzon
from registro_contratos.herramientas.contexto import Contexto

ESPERADOS = Path(__file__).parent / "demo"


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Contexto, ResultadoDemo]:
    """La demo se corre UNA vez para todas las pruebas de este archivo."""
    ctx = contexto_de_demo(tmp_path_factory.mktemp("demo") / "out")
    return ctx, procesar_buzon(ctx)


@pytest.mark.parametrize(
    ("generado", "esperado"),
    [
        ("sharepoint/maestro-contratos.csv", "maestro-contratos.csv"),
        ("sharepoint/historial.jsonl", "historial.jsonl"),
        ("procesados.json", "procesados.json"),
        ("alertas.md", "alertas.md"),
    ],
)
def test_archivo_igual_al_esperado(
    demo: tuple[Contexto, ResultadoDemo], generado: str, esperado: str
) -> None:
    ctx, _ = demo
    obtenido = ctx.ruta_out(*generado.split("/")).read_text(encoding="utf-8")
    assert obtenido == (ESPERADOS / esperado).read_text(encoding="utf-8")


def test_documentos_archivados(demo: tuple[Contexto, ResultadoDemo]) -> None:
    ctx, _ = demo
    carpeta = ctx.ruta_out("sharepoint")
    archivados = sorted(
        ruta.relative_to(carpeta).as_posix() for ruta in (carpeta / "Contratos").rglob("*.txt")
    )
    esperados = (ESPERADOS / "documentos.txt").read_text(encoding="utf-8").splitlines()
    assert archivados == esperados


def test_la_demo_no_tiene_errores_inesperados(demo: tuple[Contexto, ResultadoDemo]) -> None:
    _, resultado = demo
    assert resultado.ok, resultado.inesperados
    assert [(f.mensaje_id, f.clasificacion, f.accion) for f in resultado.filas] == [
        ("msg-001", "nuevo", "insertar"),
        ("msg-002", "nuevo", "insertar"),
        ("msg-003", "actualizacion", "actualizar"),
        ("msg-004", "duplicado", "sin_cambios"),
        ("msg-005", "rechazado", "rechazar"),
        ("msg-006", "nuevo", "insertar"),
    ]
    assert resultado.filas[-1].en_revision == [
        "valor",
        "fecha_inicio",
        "fecha_fin",
        "requiere_poliza",
    ]


def test_las_herramientas_se_llaman_en_el_orden_esperado(tmp_path: Path) -> None:
    llamadas: list[str] = []
    procesar_buzon(
        contexto_de_demo(tmp_path / "out"),
        al_llamar=lambda llamada: llamadas.append(
            f"{llamada.herramienta}:{llamada.argumentos.get('mensaje_id', '')}"
        ),
    )
    por_mensaje = ["contratos_extraer", "contratos_validar", "contratos_registrar"]
    assert llamadas == [
        "contratos_leer_buzon:",
        *(f"{h}:msg-00{n}" for n in (1, 2, 3, 4) for h in por_mensaje),
        "contratos_validar:msg-005",  # la cotización no se extrae
        "contratos_registrar:msg-005",
        *(f"{h}:msg-006" for h in por_mensaje),  # registrar se niega: hay campos en revisión
        *["contratos_confirmar_campo:msg-006"] * 4,
        "contratos_registrar:msg-006",
        "contratos_alertas:",
    ]


def test_la_demo_no_toca_datos(demo: tuple[Contexto, ResultadoDemo]) -> None:
    ctx, _ = demo
    assert ctx.raiz == RAIZ_PROYECTO
    original = (RAIZ_PROYECTO / "datos/maestro-contratos.csv").read_text(encoding="utf-8")
    assert original.count("\n") == 9  # el encabezado y los 8 contratos de siempre
