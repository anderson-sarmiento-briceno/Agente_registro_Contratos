"""Pruebas de la herramienta contratos_validar (HU-3) con los 6 mensajes de ejemplo."""

import json
from datetime import date
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.clasificacion import Validacion
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import ValidarArgs, validar

HOY = date(2026, 9, 3)


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    """Lee los datos REALES (solo lectura) y escribe en una carpeta out/ temporal."""
    return Contexto(raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out")


def _extraer_y_validar(ctx: Contexto, mensaje_id: str) -> Validacion:
    REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": mensaje_id}, ctx)
    resultado = validar(ValidarArgs(mensaje_id=mensaje_id), ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


@pytest.mark.parametrize(
    ("mensaje_id", "clasificacion", "existente"),
    [
        ("msg-001", "nuevo", None),
        ("msg-002", "nuevo", None),
        ("msg-003", "actualizacion", "CT-2026-011"),
        ("msg-004", "duplicado", "CT-2026-012"),
        ("msg-005", "rechazado", None),
        ("msg-006", "nuevo", None),
    ],
)
def test_clasificacion_de_los_seis_mensajes(
    ctx: Contexto, mensaje_id: str, clasificacion: str, existente: str | None
) -> None:
    validacion = _extraer_y_validar(ctx, mensaje_id)
    assert validacion.clasificacion == clasificacion
    assert validacion.id_contrato_existente == existente


def test_la_cotizacion_se_rechaza_sin_extraerla(ctx: Contexto) -> None:
    resultado = validar(ValidarArgs(mensaje_id="msg-005"), ctx)
    assert resultado.data is not None
    assert resultado.data.clasificacion == "rechazado"
    assert resultado.data.motivo.startswith("cotizacion.txt: no es un contrato ni un otrosí")
    assert resultado.data.motivo.endswith("(RN4)")


def test_sin_extraer_antes_da_un_error_claro(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_validar", {"mensaje_id": "msg-001"}, ctx)
    assert resultado.error == (
        "el mensaje msg-001 todavía no se ha extraído: use primero contratos_extraer"
    )


def test_el_remitente_no_registrado_se_avisa(ctx: Contexto) -> None:
    validacion = _extraer_y_validar(ctx, "msg-006")
    assert validacion.comercial is None and not validacion.remitente_registrado
    assert any("(RN10)" in aviso for aviso in validacion.avisos)
    assert _extraer_y_validar(ctx, "msg-001").comercial == "Laura Gómez Restrepo"


def test_usa_la_copia_de_trabajo_del_maestro_si_existe(ctx: Contexto) -> None:
    # Si en esta sesión ya se registró el CT-2026-015 (Paso 8), msg-001 es un duplicado.
    original = (RAIZ_PROYECTO / "datos/maestro-contratos.csv").read_text(encoding="utf-8")
    fila = (
        "CT-2026-015,Industrias Delta S.A.S.,890900111,CO,Implementación CRM,265000000,COP,"
        "2026-08-01,2027-07-31,true,cumplimiento,pendiente,Laura Gómez Restrepo,"
        "Contratos/2026/industrias-delta/CT-2026-015.txt,2026-09-03,buzon\n"
    )
    copia = ctx.ruta_out("sharepoint", "maestro-contratos.csv")
    copia.parent.mkdir(parents=True)
    copia.write_text(original + fila, encoding="utf-8")
    assert _extraer_y_validar(ctx, "msg-001").clasificacion == "duplicado"


def test_un_maestro_danado_detiene_la_validacion(ctx: Contexto) -> None:
    REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-001"}, ctx)
    copia = ctx.ruta_out("sharepoint", "maestro-contratos.csv")
    copia.parent.mkdir(parents=True)
    copia.write_text("id_contrato,cliente\nCT-1,X\n", encoding="utf-8")
    resultado = REGISTRO.ejecutar("contratos_validar", {"mensaje_id": "msg-001"}, ctx)
    assert resultado.error is not None and resultado.error.startswith("el maestro tiene errores")


def test_una_extraccion_danada_se_explica(ctx: Contexto) -> None:
    ruta = ctx.ruta_out("extracciones", "msg-001.json")
    ruta.parent.mkdir(parents=True)
    ruta.write_text('{"mensaje_id": "msg-001"}', encoding="utf-8")
    resultado = REGISTRO.ejecutar("contratos_validar", {"mensaje_id": "msg-001"}, ctx)
    assert resultado.error is not None
    assert resultado.error.startswith("la extracción guardada está dañada: msg-001.json:")


def test_no_viajan_representantes_ni_texto(ctx: Contexto) -> None:
    for mensaje_id in ("msg-003", "msg-006"):
        REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": mensaje_id}, ctx)
        resultado = REGISTRO.ejecutar("contratos_validar", {"mensaje_id": mensaje_id}, ctx)
        texto = json.dumps(resultado.data, ensure_ascii=False)
        for persona in ("Jorge Quispe", "Ernesto Villalba", "Roberto Andrade"):
            assert persona not in texto
        assert "Para constancia" not in texto


def test_deja_su_linea_en_el_log(ctx: Contexto) -> None:
    _extraer_y_validar(ctx, "msg-003")
    ultima = json.loads(ctx.ruta_log.read_text(encoding="utf-8").splitlines()[-1])
    assert ultima["herramienta"] == "contratos_validar"
    assert ultima["resumen"] == (
        "actualizacion CT-2026-011; revisión: 0, diferencias: 2, avisos: 1"
    )


def test_esta_en_el_registro_unico() -> None:
    herramienta = REGISTRO.obtener("contratos_validar")
    assert herramienta is not None
    propiedades = herramienta.esquema()["properties"]
    assert isinstance(propiedades, dict) and list(propiedades) == ["mensaje_id"]
    assert not herramienta.requiere_confirmacion
