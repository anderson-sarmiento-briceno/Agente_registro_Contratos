"""Pruebas de contratos_descartar (D143, Paso 22): la analista cierra un mensaje sin
registrarlo, con un motivo y con el botón Aprobar. Leen datos/ reales (solo lectura) y
escriben en un out/ temporal."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.maestro import EntradaHistorial
from registro_contratos.dominio.procesados import MensajeProcesado
from registro_contratos.herramientas.base import REGISTRO, Json
from registro_contratos.herramientas.contexto import Contexto

HOY = date(2026, 9, 3)
MOMENTO = datetime(2026, 9, 3, 15, 30, tzinfo=UTC)
MOTIVO = "es un reenvío con un valor equivocado; el comercial enviará el correcto"
DESCARTAR_006 = {"mensaje_id": "msg-006", "motivo": MOTIVO}


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    return Contexto(
        raiz=RAIZ_PROYECTO,
        hoy=HOY,
        carpeta_out=tmp_path / "out",
        reloj=lambda: MOMENTO,
        usuario="laura.analista",
    )


def _llamar(ctx: Contexto, nombre: str, **argumentos: object) -> Json:
    """Como en test_registrar.py: las que piden confirmación van APROBADAS."""
    herramienta = REGISTRO.obtener(nombre)
    assert herramienta is not None
    if herramienta.requiere_confirmacion:
        resultado = REGISTRO.ejecutar_aprobada(nombre, argumentos, ctx)
    else:
        resultado = REGISTRO.ejecutar(nombre, argumentos, ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


def _tarjeta(ctx: Contexto, argumentos: dict[str, object]) -> str | None:
    herramienta = REGISTRO.obtener("contratos_descartar")
    assert herramienta is not None and herramienta.requiere_confirmacion
    descripcion = herramienta.describir(argumentos, ctx)
    assert descripcion.ok or descripcion.error
    return descripcion.data if descripcion.ok else descripcion.error


def _historial(ctx: Contexto) -> list[dict[str, object]]:
    ruta = ctx.ruta_out("sharepoint", "historial.jsonl")
    return [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines()]


def test_la_tarjeta_dice_que_se_cierra_sin_tocar_el_maestro(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    assert _tarjeta(ctx, DESCARTAR_006) == (
        "Se cerrará msg-006 (CM-2026-03) sin cambiar el maestro y no volverá a aparecer "
        f"como pendiente; motivo: «{MOTIVO}»."
    )
    # Armar la tarjeta no escribe nada.
    assert not ctx.ruta_out("procesados.json").exists()


def test_sin_extraer_tambien_se_puede_descartar(ctx: Contexto) -> None:
    """La cotización (msg-005) ni siquiera se extrae: la tarjeta no nombra un contrato."""
    assert _tarjeta(ctx, {"mensaje_id": "msg-005", "motivo": "no es un contrato"}) == (
        "Se cerrará msg-005 sin cambiar el maestro y no volverá a aparecer como pendiente; "
        "motivo: «no es un contrato»."
    )


def test_sin_aprobacion_no_se_descarta(ctx: Contexto) -> None:
    """Principio 3: aunque alguien la llame directamente, sin Aprobar no escribe."""
    resultado = REGISTRO.ejecutar("contratos_descartar", DESCARTAR_006, ctx)
    assert resultado.error is not None and "botón Aprobar" in resultado.error
    assert not ctx.ruta_out("procesados.json").exists()


def test_aprobado_queda_procesado_con_el_motivo_y_el_maestro_no_cambia(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    resultado = _llamar(ctx, "contratos_descartar", **DESCARTAR_006)
    assert resultado == {
        "mensaje_id": "msg-006",
        "accion": "descartar",
        "id_contrato": "CM-2026-03",
        "motivo": MOTIVO,
        "descartado_por": "laura.analista",
    }

    # procesados.json: cuenta como rechazado (no llegó al maestro), con el porqué.
    procesados = json.loads(ctx.ruta_out("procesados.json").read_text(encoding="utf-8"))
    assert procesados == {
        "msg-006": {
            "clasificacion": "rechazado",
            "fecha": "2026-09-03",
            "id_contrato": None,
            "motivo": f"descartado por laura.analista: {MOTIVO}",
        }
    }
    # El historial deja la evidencia: qué, por qué y quién.
    assert _historial(ctx) == [
        {
            "ts": "2026-09-03T15:30:00Z",
            "fecha": "2026-09-03",
            "mensaje_id": "msg-006",
            "id_contrato": "CM-2026-03",
            "accion": "descartar",
            "cambios": [],
            "documento": None,
            "confirmados": [],
            "revision_sin_resolver": [],
            "motivo": MOTIVO,
            "por": "laura.analista",
        }
    ]
    # El maestro no se tocó: ni siquiera se hizo la copia de trabajo.
    assert not ctx.ruta_out("sharepoint", "maestro-contratos.csv").exists()


def test_descartado_ya_no_esta_pendiente_ni_se_registra(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_descartar", **DESCARTAR_006)
    buzon = _llamar(ctx, "contratos_leer_buzon")
    assert isinstance(buzon, dict) and isinstance(buzon["mensajes"], list)
    pendientes = [m["id"] for m in buzon["mensajes"] if isinstance(m, dict)]
    assert "msg-006" not in pendientes

    # Registrar después no escribe nada: ya está procesado.
    registro = _llamar(ctx, "contratos_registrar", mensaje_id="msg-006")
    assert isinstance(registro, dict) and registro["accion"] == "ya_procesado"


def test_no_se_descarta_dos_veces_ni_lo_ya_registrado(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-001")
    _llamar(ctx, "contratos_registrar", mensaje_id="msg-001")
    error = _tarjeta(ctx, {"mensaje_id": "msg-001", "motivo": "ya no lo quiero"})
    assert error == "el mensaje msg-001 ya se procesó (nuevo); no se puede descartar"


def test_un_mensaje_que_no_existe_no_tiene_tarjeta(ctx: Contexto) -> None:
    error = _tarjeta(ctx, {"mensaje_id": "msg-999", "motivo": "no existe"})
    assert error is not None and error.startswith("no se pudo leer el mensaje msg-999")


@pytest.mark.parametrize("motivo", ["", "no", "x" * 301])
def test_el_motivo_es_obligatorio_y_corto(ctx: Contexto, motivo: str) -> None:
    resultado = REGISTRO.ejecutar_aprobada(
        "contratos_descartar", {"mensaje_id": "msg-006", "motivo": motivo}, ctx
    )
    assert resultado.error is not None
    assert resultado.error.startswith("argumentos no válidos para contratos_descartar")


def test_las_lineas_de_siempre_no_cambian_de_forma() -> None:
    """Sin descarte, ni el historial ni procesados.json traen las claves nuevas: los
    archivos de antes del Paso 22 (y los golden de la demo) siguen iguales."""
    entrada = EntradaHistorial(
        ts=MOMENTO, fecha=HOY, mensaje_id="msg-001", id_contrato="CT-1", accion="insertar"
    )
    assert "motivo" not in json.loads(entrada.model_dump_json())
    assert "por" not in entrada.model_dump()
    procesado = MensajeProcesado(clasificacion="nuevo", fecha=HOY, id_contrato="CT-1")
    assert procesado.model_dump(mode="json") == {
        "clasificacion": "nuevo",
        "fecha": "2026-09-03",
        "id_contrato": "CT-1",
    }
