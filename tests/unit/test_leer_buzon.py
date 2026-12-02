"""Pruebas de la herramienta contratos_leer_buzon (HU-1), con los 6 mensajes de ejemplo."""

import json
from datetime import date
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.buzon import BuzonPendiente, MensajeBuzon
from registro_contratos.herramientas.base import REGISTRO, SinArgumentos
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import leer_buzon

HOY = date(2026, 9, 3)


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    """Lee los datos REALES (solo lectura) y escribe en una carpeta out/ temporal."""
    return Contexto(raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out")


@pytest.fixture
def ctx_copia(raiz_copia: Path) -> Contexto:
    """Trabaja sobre una COPIA de datos/, para las pruebas que la rompen a propósito."""
    return Contexto(raiz=raiz_copia, hoy=HOY)


def _buzon(ctx: Contexto) -> BuzonPendiente:
    resultado = leer_buzon(SinArgumentos(), ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


def _mensaje(buzon: BuzonPendiente, mensaje_id: str) -> MensajeBuzon:
    return next(m for m in buzon.mensajes if m.id == mensaje_id)


def _escribir_procesados(ctx: Contexto, contenido: str) -> None:
    ruta = ctx.ruta_out("procesados.json")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido, encoding="utf-8")


# --- Los 6 mensajes de ejemplo -------------------------------------------------------
def test_lista_los_seis_pendientes_en_orden(ctx: Contexto) -> None:
    buzon = _buzon(ctx)
    assert [m.id for m in buzon.mensajes] == [f"msg-00{n}" for n in range(1, 7)]
    assert buzon.ya_procesados == []


@pytest.mark.parametrize(
    ("mensaje_id", "tiene_contrato", "tipo", "adjunto"),
    [
        ("msg-001", True, "contrato", "contrato.txt"),
        ("msg-002", True, "contrato", "contrato.txt"),
        ("msg-003", True, "otrosi", "otrosi.txt"),
        ("msg-004", True, "contrato", "contrato.txt"),
        ("msg-005", False, "ninguno", None),
        ("msg-006", True, "contrato", "contrato.txt"),
    ],
)
def test_que_trae_cada_mensaje(
    ctx: Contexto, mensaje_id: str, tiene_contrato: bool, tipo: str, adjunto: str | None
) -> None:
    mensaje = _mensaje(_buzon(ctx), mensaje_id)
    assert mensaje.tiene_contrato is tiene_contrato
    assert mensaje.tipo_documento == tipo
    assert mensaje.adjunto_contrato == adjunto


def test_la_cotizacion_dice_por_que_no_es_contrato(ctx: Contexto) -> None:
    motivo = _mensaje(_buzon(ctx), "msg-005").motivo
    assert motivo.startswith("cotizacion.txt: no es un contrato ni un otrosí")


def test_comercial_resuelto_desde_comerciales_json(ctx: Contexto) -> None:
    buzon = _buzon(ctx)
    assert _mensaje(buzon, "msg-001").comercial == "Laura Gómez Restrepo"
    assert _mensaje(buzon, "msg-003").comercial == "Carlos Ruiz Medina"
    assert _mensaje(buzon, "msg-005").comercial == "Andrés Molina Pardo"


def test_remitente_no_registrado_se_avisa_pero_no_bloquea(ctx: Contexto) -> None:
    buzon = _buzon(ctx)
    mensaje = _mensaje(buzon, "msg-006")
    assert mensaje.comercial is None
    assert mensaje.remitente_registrado is False
    assert mensaje.tiene_contrato  # sigue en la lista y con su contrato (RN10)
    assert buzon.avisos == [
        "msg-006: el remitente jperez@periferia-ficticia.com no está en comerciales.json; "
        "el campo comercial quedará vacío para completarlo (RN10)"
    ]


def test_no_devuelve_el_cuerpo_ni_el_texto_del_contrato(ctx: Contexto) -> None:
    # Lo que viaja al modelo es este JSON: no debe traer el cuerpo del correo, ni
    # cláusulas del contrato, ni nombres de representantes legales.
    resultado = REGISTRO.ejecutar("contratos_leer_buzon", {}, ctx)
    assert resultado.ok
    texto = json.dumps(resultado.data, ensure_ascii=False)
    assert "cuerpo" not in texto
    assert "favor gestionar con el corredor" not in texto  # frase del cuerpo de msg-001
    assert "PRIMERA. OBJETO" not in texto  # texto del contrato
    for representante in ("Mauricio Salgado Ríos", "Ernesto Villalba Cano", "Roberto Andrade"):
        assert representante not in texto


def test_desde_json_la_fecha_viaja_como_texto(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_leer_buzon", {}, ctx)
    assert resultado.data is not None
    mensajes = resultado.data["mensajes"]
    assert isinstance(mensajes, list)
    assert mensajes[0]["fecha"] == "2026-08-04T09:12:00-05:00"


def test_no_acepta_argumentos(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_leer_buzon", {"todos": True}, ctx)
    assert not resultado.ok


def test_deja_su_linea_en_el_log(ctx: Contexto) -> None:
    leer_buzon(SinArgumentos(), ctx)
    linea = json.loads(ctx.ruta_log.read_text(encoding="utf-8").splitlines()[0])
    assert linea["herramienta"] == "contratos_leer_buzon"
    assert linea["resumen"] == "6 pendientes, 5 con contrato, 0 ya procesados, 1 avisos"


# --- Pendientes y procesados ---------------------------------------------------------
def test_los_procesados_no_vuelven_a_aparecer(ctx: Contexto) -> None:
    procesados = {
        "msg-001": {"clasificacion": "nuevo", "fecha": "2026-09-03", "id_contrato": "CT-2026-015"},
        "msg-005": {"clasificacion": "rechazado", "fecha": "2026-09-03"},
    }
    _escribir_procesados(ctx, json.dumps(procesados))
    buzon = _buzon(ctx)
    assert [m.id for m in buzon.mensajes] == ["msg-002", "msg-003", "msg-004", "msg-006"]
    assert buzon.ya_procesados == ["msg-001", "msg-005"]


def test_procesados_danado_detiene_con_mensaje_claro(ctx: Contexto) -> None:
    _escribir_procesados(ctx, '{"msg-001": ')
    resultado = leer_buzon(SinArgumentos(), ctx)
    assert not resultado.ok
    assert resultado.error is not None
    assert resultado.error.startswith("procesados.json está dañado (no es un JSON válido")


def test_procesados_con_clasificacion_desconocida_es_error(ctx: Contexto) -> None:
    _escribir_procesados(ctx, '{"msg-001": {"clasificacion": "aprobado", "fecha": "2026-09-03"}}')
    resultado = leer_buzon(SinArgumentos(), ctx)
    assert resultado.error is not None and "«aprobado» no es un valor permitido" in resultado.error


# --- Mensajes con problemas: el lote sigue -------------------------------------------
def test_adjunto_faltante_no_tumba_el_lote(ctx_copia: Contexto) -> None:
    (ctx_copia.raiz / "datos/buzon/msg-002/contrato.txt").unlink()
    buzon = _buzon(ctx_copia)
    assert len(buzon.mensajes) == 6
    mensaje = _mensaje(buzon, "msg-002")
    assert not mensaje.tiene_contrato
    assert mensaje.motivo == "el adjunto contrato.txt no se pudo leer o está vacío"
    assert "datos/buzon/msg-002/contrato.txt: el archivo no existe" in buzon.avisos


def test_correo_danado_se_avisa_y_los_demas_siguen(ctx_copia: Contexto) -> None:
    (ctx_copia.raiz / "datos/buzon/msg-003/correo.json").write_text("{", encoding="utf-8")
    buzon = _buzon(ctx_copia)
    assert [m.id for m in buzon.mensajes] == ["msg-001", "msg-002", "msg-004", "msg-005", "msg-006"]
    assert any(a.startswith("datos/buzon/msg-003/correo.json: no es un JSON") for a in buzon.avisos)


def test_correo_sin_adjuntos(ctx_copia: Contexto) -> None:
    ruta = ctx_copia.raiz / "datos/buzon/msg-004"
    correo = json.loads((ruta / "correo.json").read_bytes())
    correo["adjuntos"] = []
    (ruta / "correo.json").write_text(json.dumps(correo), encoding="utf-8")
    (ruta / "contrato.txt").unlink()
    mensaje = _mensaje(_buzon(ctx_copia), "msg-004")
    assert not mensaje.tiene_contrato
    assert mensaje.motivo == "el correo no trae adjuntos"


def test_dos_documentos_contractuales_se_avisa(ctx_copia: Contexto) -> None:
    ruta = ctx_copia.raiz / "datos/buzon/msg-001"
    (ruta / "segundo.txt").write_bytes((ruta / "contrato.txt").read_bytes())
    correo = json.loads((ruta / "correo.json").read_bytes())
    correo["adjuntos"] = ["contrato.txt", "segundo.txt"]
    (ruta / "correo.json").write_text(json.dumps(correo), encoding="utf-8")
    buzon = _buzon(ctx_copia)
    assert _mensaje(buzon, "msg-001").adjunto_contrato == "contrato.txt"
    assert any("trae más de un documento contractual" in a for a in buzon.avisos)


def test_esta_en_el_registro_unico() -> None:
    herramienta = REGISTRO.obtener("contratos_leer_buzon")
    assert herramienta is not None
    assert herramienta.esquema()["properties"] == {}
    assert not herramienta.requiere_confirmacion
