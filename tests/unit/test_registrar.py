"""Pruebas de contratos_confirmar_campo y contratos_registrar (HU-4 y HU-5, Paso 8),
con los 6 mensajes de ejemplo. Leen datos/ reales (solo lectura) y escriben en un out/
temporal."""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import get_args

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.extraccion.almacen import guardar_extraccion, leer_extraccion
from registro_contratos.dominio.extraccion.confianza import CAMPOS_REVISABLES, campo
from registro_contratos.dominio.lectura import leer_maestro
from registro_contratos.herramientas.base import REGISTRO, Json, Resultado
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import CampoConfirmable

HOY = date(2026, 9, 3)
MOMENTO = datetime(2026, 9, 3, 15, 30, tzinfo=UTC)
MENSAJES = ("msg-001", "msg-002", "msg-003", "msg-004", "msg-005", "msg-006")


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    """Fecha y reloj fijos: el historial sale siempre igual."""
    return Contexto(
        raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out", reloj=lambda: MOMENTO
    )


def _ejecutar(ctx: Contexto, nombre: str, argumentos: Mapping[str, object]) -> Resultado[Json]:
    """Llama la herramienta por el registro. Las que requieren confirmación van como
    APROBADAS: aquí se prueba lo que hace la herramienta; el botón (la tarjeta, aprobar,
    rechazar) se prueba en test_ciclo.py."""
    herramienta = REGISTRO.obtener(nombre)
    if herramienta is not None and herramienta.requiere_confirmacion:
        return REGISTRO.ejecutar_aprobada(nombre, argumentos, ctx)
    return REGISTRO.ejecutar(nombre, argumentos, ctx)


def _llamar(ctx: Contexto, nombre: str, **argumentos: object) -> Json:
    """Llama la herramienta como lo hará el agente y exige que salga bien."""
    resultado = _ejecutar(ctx, nombre, argumentos)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


def _registrar(ctx: Contexto, mensaje_id: str) -> Json:
    if mensaje_id != "msg-005":  # la cotización no se extrae: se rechaza directamente
        _llamar(ctx, "contratos_extraer", mensaje_id=mensaje_id)
    return _llamar(ctx, "contratos_registrar", mensaje_id=mensaje_id)


def _confirmar_msg_006(ctx: Contexto) -> None:
    """Lo que haría la analista: acepta el valor 0, el inicio y la póliza, y corrige el fin."""
    for nombre in ("valor", "fecha_inicio", "requiere_poliza"):
        _llamar(
            ctx, "contratos_confirmar_campo", mensaje_id="msg-006", campo=nombre, decision="aceptar"
        )
    _llamar(
        ctx,
        "contratos_confirmar_campo",
        mensaje_id="msg-006",
        campo="fecha_fin",
        decision="corregir",
        valor="2027-08-31",
    )


def _maestro(ctx: Contexto) -> dict[str, Mapping[str, str]]:
    ruta = ctx.ruta_out("sharepoint", "maestro-contratos.csv")
    lectura = leer_maestro(ctx.raiz, ruta)
    assert lectura.errores == []
    return {fila.id_contrato: fila.a_csv() for fila in lectura.datos}


def _historial(ctx: Contexto) -> list[dict[str, object]]:
    texto = ctx.ruta_out("sharepoint", "historial.jsonl").read_text(encoding="utf-8")
    return [json.loads(linea) for linea in texto.splitlines()]


# --- Los 6 mensajes ------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mensaje_id", "accion", "id_contrato"),
    [
        ("msg-001", "insertar", "CT-2026-015"),
        ("msg-002", "insertar", "CT-2026-016"),
        ("msg-003", "actualizar", "CT-2026-011"),
        ("msg-004", "sin_cambios", "CT-2026-012"),
        ("msg-005", "rechazar", None),
    ],
)
def test_accion_de_cada_mensaje(
    ctx: Contexto, mensaje_id: str, accion: str, id_contrato: str | None
) -> None:
    resultado = _registrar(ctx, mensaje_id)
    assert (resultado["accion"], resultado["id_contrato"]) == (accion, id_contrato)


def test_los_seis_mensajes_dejan_el_maestro_esperado(ctx: Contexto) -> None:
    original = (RAIZ_PROYECTO / "datos/maestro-contratos.csv").read_bytes()
    for mensaje_id in MENSAJES[:5]:
        _registrar(ctx, mensaje_id)
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    _confirmar_msg_006(ctx)
    _llamar(ctx, "contratos_registrar", mensaje_id="msg-006")

    maestro = _maestro(ctx)
    assert len(maestro) == 8 + 3  # 3 contratos nuevos; el duplicado no se agregó
    assert maestro["CT-2026-015"]["estado_poliza"] == "pendiente"  # nuevo con póliza (RN9)
    assert maestro["CT-2026-015"]["comercial"] == "Laura Gómez Restrepo"
    assert maestro["CT-2026-015"]["ruta_sharepoint"] == (
        "Contratos/2026/industrias-delta/CT-2026-015.txt"
    )
    assert maestro["CT-2026-016"]["estado_poliza"] == "no_aplica"  # sin póliza
    otrosi = maestro["CT-2026-011"]
    assert (otrosi["valor"], otrosi["fecha_fin"], otrosi["estado_poliza"]) == (
        "520000",  # sin decimales en cero, como el resto del maestro (D141)
        "2027-11-01",
        "pendiente",  # se amplió el plazo de un contrato con póliza (RN9)
    )
    caribe = maestro["CM-2026-03"]
    assert (caribe["valor"], caribe["fecha_fin"], caribe["comercial"]) == ("0", "2027-08-31", "")
    # datos/ nunca se toca (RN6).
    assert (RAIZ_PROYECTO / "datos/maestro-contratos.csv").read_bytes() == original


def test_los_documentos_quedan_archivados_tal_cual(ctx: Contexto) -> None:
    for mensaje_id in ("msg-001", "msg-003"):
        _registrar(ctx, mensaje_id)
    sharepoint = ctx.ruta_out("sharepoint")
    pares = [
        ("msg-001/contrato.txt", "Contratos/2026/industrias-delta/CT-2026-015.txt"),
        ("msg-003/otrosi.txt", "Contratos/2026/minera-los-andes/CT-2026-011_otrosi-1.txt"),
    ]
    for origen, destino in pares:
        assert _huella(RAIZ_PROYECTO / "datos/buzon" / origen) == _huella(sharepoint / destino)


def test_el_otrosi_deja_sus_cambios_en_el_historial(ctx: Contexto) -> None:
    resultado = _registrar(ctx, "msg-003")
    assert resultado["cambios"] == [
        {"campo": "valor", "antes": "350000", "ahora": "520000"},
        {"campo": "fecha_fin", "antes": "2027-05-01", "ahora": "2027-11-01"},
        {"campo": "estado_poliza", "antes": "vigente", "ahora": "pendiente"},
    ]
    [entrada] = _historial(ctx)
    assert entrada == {
        "ts": "2026-09-03T15:30:00Z",
        "fecha": "2026-09-03",
        "mensaje_id": "msg-003",
        "id_contrato": "CT-2026-011",
        "accion": "actualizar",
        "cambios": resultado["cambios"],
        "documento": "Contratos/2026/minera-los-andes/CT-2026-011_otrosi-1.txt",
        "confirmados": [],
        "revision_sin_resolver": [],
    }


def test_procesados_guarda_la_clasificacion_de_cada_mensaje(ctx: Contexto) -> None:
    for mensaje_id in MENSAJES[:5]:
        _registrar(ctx, mensaje_id)
    procesados = json.loads(ctx.ruta_out("procesados.json").read_text(encoding="utf-8"))
    assert {m: p["clasificacion"] for m, p in procesados.items()} == {
        "msg-001": "nuevo",
        "msg-002": "nuevo",
        "msg-003": "actualizacion",
        "msg-004": "duplicado",
        "msg-005": "rechazado",
    }
    # El buzón ya solo muestra lo que falta.
    buzon = _llamar(ctx, "contratos_leer_buzon")
    pendientes = buzon["mensajes"]
    assert isinstance(pendientes, list)
    assert [m["id"] for m in pendientes if isinstance(m, dict)] == ["msg-006"]


# --- Lo dudoso no se registra sin la persona (principio 3) ---------------------------
def test_msg_006_no_se_registra_hasta_confirmar(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    resultado = REGISTRO.ejecutar("contratos_registrar", {"mensaje_id": "msg-006"}, ctx)
    assert resultado.error == (
        "requiere revisión: valor, fecha_inicio, fecha_fin, requiere_poliza. Confirme cada "
        "campo con contratos_confirmar_campo antes de registrar"
    )
    assert not ctx.ruta_out("sharepoint").exists()  # no se escribió nada
    assert not ctx.ruta_out("procesados.json").exists()


def test_cada_confirmacion_dice_lo_que_falta(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    resultado = _llamar(
        ctx,
        "contratos_confirmar_campo",
        mensaje_id="msg-006",
        campo="fecha_fin",
        decision="corregir",
        valor="2027-08-31",
    )
    assert resultado == {
        "mensaje_id": "msg-006",
        "campo": "fecha_fin",
        "decision": "corregir",
        "valor_anterior": "2027-07-31",
        "valor_confirmado": "2027-08-31",
        "confirmado_por": "analista",
        "requiere_revision": ["valor", "fecha_inicio", "requiere_poliza"],
    }


def test_al_registrar_msg_006_el_historial_dice_que_campos_confirmo(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    _confirmar_msg_006(ctx)
    resultado = _llamar(ctx, "contratos_registrar", mensaje_id="msg-006")
    assert (resultado["accion"], resultado["estado_poliza"]) == ("insertar", "pendiente")
    [entrada] = _historial(ctx)
    assert entrada["confirmados"] == ["valor", "fecha_inicio", "fecha_fin", "requiere_poliza"]


def test_un_valor_corregido_invalido_no_se_guarda(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    resultado = _ejecutar(
        ctx,
        "contratos_confirmar_campo",
        {
            "mensaje_id": "msg-006",
            "campo": "fecha_fin",
            "decision": "corregir",
            "valor": "31/08/2027",
        },
    )
    assert resultado.error == "fecha_fin: la fecha «31/08/2027» debe tener el formato AAAA-MM-DD"
    guardada = leer_extraccion(ctx.ruta_out("extracciones"), "msg-006")
    assert guardada is not None and guardada.confirmaciones == []


def test_sin_aprobacion_la_confirmacion_no_se_guarda(ctx: Contexto) -> None:
    """D77: aunque alguien llame la herramienta directamente, sin Aprobar no escribe."""
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    argumentos = {"mensaje_id": "msg-006", "campo": "valor", "decision": "aceptar"}
    resultado = REGISTRO.ejecutar("contratos_confirmar_campo", argumentos, ctx)
    assert resultado.error is not None and "botón Aprobar" in resultado.error
    guardada = leer_extraccion(ctx.ruta_out("extracciones"), "msg-006")
    assert guardada is not None and guardada.confirmaciones == []


@pytest.mark.parametrize(
    ("argumentos", "tarjeta"),
    [
        (
            {"campo": "fecha_fin", "decision": "corregir", "valor": "2027-08-31"},
            "Se escribirá «2027-08-31» en fecha_fin de CM-2026-03 (msg-006); "
            "el documento decía «2027-07-31».",
        ),
        (
            {"campo": "valor", "decision": "aceptar"},
            "Se confirmará «0» en valor de CM-2026-03 (msg-006), el valor propuesto.",
        ),
    ],
)
def test_la_tarjeta_dice_que_se_va_a_escribir(
    ctx: Contexto, argumentos: dict[str, object], tarjeta: str
) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    assert herramienta.describir({"mensaje_id": "msg-006", **argumentos}, ctx).data == tarjeta
    # Armar la tarjeta no confirma nada.
    guardada = leer_extraccion(ctx.ruta_out("extracciones"), "msg-006")
    assert guardada is not None and guardada.confirmaciones == []


def test_si_corrige_dos_veces_la_tarjeta_nombra_la_confirmacion_anterior(ctx: Contexto) -> None:
    """Piloto (Paso 22): el valor que se reemplaza se nombra por su origen. La segunda
    corrección reemplaza lo que ella misma confirmó, no lo que decía el documento."""
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    _llamar(
        ctx, "contratos_confirmar_campo",
        mensaje_id="msg-006", campo="fecha_fin", decision="corregir", valor="2027-08-31",
    )
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    argumentos = {
        "mensaje_id": "msg-006",
        "campo": "fecha_fin",
        "decision": "corregir",
        "valor": "2027-09-30",
    }
    assert herramienta.describir(argumentos, ctx).data == (
        "Se escribirá «2027-09-30» en fecha_fin de CM-2026-03 (msg-006); "
        "antes se había confirmado «2027-08-31»."
    )


def test_no_hay_tarjeta_para_un_valor_invalido(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    argumentos = {
        "mensaje_id": "msg-006", "campo": "fecha_fin", "decision": "corregir", "valor": "mañana",
    }
    descripcion = herramienta.describir(argumentos, ctx)
    assert descripcion.error == "fecha_fin: la fecha «mañana» debe tener el formato AAAA-MM-DD"


def test_un_campo_que_no_existe_lo_rechaza_el_esquema(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar(
        "contratos_confirmar_campo",
        {"mensaje_id": "msg-006", "campo": "representante", "decision": "aceptar"},
        ctx,
    )
    assert resultado.error is not None
    assert resultado.error.startswith("argumentos no válidos para contratos_confirmar_campo")


def test_volver_a_extraer_no_borra_lo_confirmado(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    _confirmar_msg_006(ctx)
    extraccion = _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    assert extraccion["requiere_revision"] == []
    assert _llamar(ctx, "contratos_registrar", mensaje_id="msg-006")["accion"] == "insertar"


def test_una_extraccion_anterior_danada_se_reemplaza_con_aviso(ctx: Contexto) -> None:
    ruta = ctx.ruta_out("extracciones", "msg-006.json")
    ruta.parent.mkdir(parents=True)
    ruta.write_text("{}", encoding="utf-8")
    extraccion = _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    contrato = extraccion["contrato"]
    assert isinstance(contrato, dict)
    assert "la extracción anterior estaba dañada" in contrato["avisos"][-1]


# --- Registrar dos veces no duplica nada (HU-5) --------------------------------------
def test_registrar_dos_veces_no_duplica(ctx: Contexto) -> None:
    _registrar(ctx, "msg-001")
    maestro = ctx.ruta_out("sharepoint", "maestro-contratos.csv").read_bytes()
    segunda = _llamar(ctx, "contratos_registrar", mensaje_id="msg-001")
    assert (segunda["accion"], segunda["id_contrato"]) == ("ya_procesado", "CT-2026-015")
    assert ctx.ruta_out("sharepoint", "maestro-contratos.csv").read_bytes() == maestro
    assert len(_historial(ctx)) == 1


def test_un_mensaje_registrado_ya_no_se_confirma(ctx: Contexto) -> None:
    _registrar(ctx, "msg-001")
    resultado = _ejecutar(
        ctx,
        "contratos_confirmar_campo",
        {"mensaje_id": "msg-001", "campo": "valor", "decision": "aceptar"},
    )
    assert resultado.error == (
        "el mensaje msg-001 ya se registró (nuevo); sus campos ya no se pueden cambiar"
    )


def test_un_procesados_danado_detiene_el_registro(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-001")
    ruta = ctx.ruta_out("procesados.json")
    ruta.write_text("[1, 2]", encoding="utf-8")
    resultado = REGISTRO.ejecutar("contratos_registrar", {"mensaje_id": "msg-001"}, ctx)
    assert resultado.error is not None and resultado.error.startswith("procesados.json está dañado")
    assert not ctx.ruta_out("sharepoint").exists()


# --- Un duplicado con un conflicto no bloquea (decisión 3 del Paso 8) ----------------
def test_un_duplicado_con_conflicto_se_marca_y_queda_anotado(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-004")
    carpeta = ctx.ruta_out("extracciones")
    guardada = leer_extraccion(carpeta, "msg-004")
    assert guardada is not None
    # El mismo CT-2026-012, pero el documento trae el país equivocado.
    guardar_extraccion(
        carpeta, guardada.model_copy(update={"pais": campo("PA", "solo_identificador")})
    )
    resultado = _llamar(ctx, "contratos_registrar", mensaje_id="msg-004")
    assert resultado["accion"] == "sin_cambios"
    [entrada] = _historial(ctx)
    revision = entrada["revision_sin_resolver"]
    assert isinstance(revision, list) and [r["campo"] for r in revision] == ["pais"]


# --- Seguridad y registro único -------------------------------------------------------
def test_el_log_no_lleva_valores_ni_nombres(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-006")
    _confirmar_msg_006(ctx)
    _llamar(ctx, "contratos_registrar", mensaje_id="msg-006")
    log = ctx.ruta_log.read_text(encoding="utf-8")
    for prohibido in ("2027-08-31", "Ernesto Villalba", "Distribuidora Caribe"):
        assert prohibido not in log
    ultima = json.loads(log.splitlines()[-1])
    assert ultima["resumen"] == "insertar CM-2026-03; cambios: 0"


def test_confirmar_campo_requiere_aprobacion_y_registrar_no() -> None:
    confirmar = REGISTRO.obtener("contratos_confirmar_campo")
    registrar = REGISTRO.obtener("contratos_registrar")
    assert confirmar is not None and confirmar.requiere_confirmacion
    assert registrar is not None and not registrar.requiere_confirmacion
    propiedades = confirmar.esquema()["properties"]
    assert isinstance(propiedades, dict)
    assert list(propiedades) == ["mensaje_id", "campo", "decision", "valor"]


def test_los_campos_confirmables_son_los_revisables() -> None:
    """Los de la extracción, y estado_poliza, que se confirma sobre el maestro (D144)."""
    assert get_args(CampoConfirmable) == (*CAMPOS_REVISABLES, "estado_poliza")


def _huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()
