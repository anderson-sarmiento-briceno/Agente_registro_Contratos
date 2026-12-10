"""Pruebas de la póliza adjunta (D144, Paso 22): se lee la póliza que llega en el mismo
correo, se avisa si cubre el contrato y la analista la marca vigente con el botón Aprobar.
Usan el lote del piloto (msg-107: contrato + póliza de cumplimiento) en una raíz temporal."""

import csv
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.documentos import ES_POLIZA, detectar_documento
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.dominio.polizas_adjuntas import (
    PolizaAdjunta,
    evaluar_cobertura,
    leer_poliza,
)
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas
from registro_contratos.herramientas.base import REGISTRO, Json
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.piloto import preparar_raiz

HOY = date(2026, 9, 3)
MOMENTO = datetime(2026, 9, 3, 15, 30, tzinfo=UTC)
POLIZA_107 = (RAIZ_PROYECTO / "piloto" / "buzon" / "msg-107" / "poliza.txt").read_text(
    encoding="utf-8"
)
ACEPTAR_POLIZA = {"mensaje_id": "msg-107", "campo": "estado_poliza", "decision": "aceptar"}


@pytest.fixture(scope="module")
def reglas() -> Reglas:
    return cargar_reglas(ruta_reglas(RAIZ_PROYECTO))


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    raiz = preparar_raiz(tmp_path / "raiz")
    return Contexto(
        raiz=raiz, hoy=HOY, carpeta_out=raiz / "out", reloj=lambda: MOMENTO, usuario="laura"
    )


def _llamar(ctx: Contexto, nombre: str, **argumentos: object) -> Json:
    herramienta = REGISTRO.obtener(nombre)
    assert herramienta is not None
    if herramienta.requiere_confirmacion:
        resultado = REGISTRO.ejecutar_aprobada(nombre, argumentos, ctx)
    else:
        resultado = REGISTRO.ejecutar(nombre, argumentos, ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    return resultado.data


def _registrar(ctx: Contexto, mensaje_id: str) -> dict[str, object]:
    _llamar(ctx, "contratos_extraer", mensaje_id=mensaje_id)
    registro = _llamar(ctx, "contratos_registrar", mensaje_id=mensaje_id)
    assert isinstance(registro, dict)
    return registro


def _fila(ctx: Contexto, id_contrato: str) -> dict[str, str]:
    ruta = ctx.ruta_out("sharepoint", "maestro-contratos.csv")
    with ruta.open(encoding="utf-8", newline="") as archivo:
        return next(f for f in csv.DictReader(archivo) if f["id_contrato"] == id_contrato)


def _fila_modelo(**cambios: object) -> FilaMaestro:
    """Una fila como la de CT-2026-021 recién registrada, con la póliza pendiente."""
    datos: dict[str, object] = {
        "id_contrato": "CT-2026-021",
        "cliente": "Hotelera del Caribe S.A.S.",
        "nit_cliente": "806004321",
        "pais": "CO",
        "objeto": "Mesa de servicio",
        "valor": "340000000",
        "moneda": "COP",
        "fecha_inicio": "2026-09-01",
        "fecha_fin": "2027-08-31",
        "requiere_poliza": "true",
        "tipo_poliza": "cumplimiento",
        "estado_poliza": "pendiente",
        "comercial": "Laura Gómez Restrepo",
        "ruta_sharepoint": "Contratos/2026/hotelera-del-caribe/CT-2026-021.txt",
        "fecha_registro": "2026-09-03",
        "fuente": "buzon",
        **cambios,
    }
    return FilaMaestro.model_validate(datos)


# --- Leer la póliza -----------------------------------------------------------------
def test_la_poliza_no_es_un_contrato_y_lo_dice(reglas: Reglas) -> None:
    deteccion = detectar_documento(POLIZA_107, reglas.siglas_identificador)
    assert deteccion.tipo == "otro"
    assert deteccion.motivo == ES_POLIZA


def test_se_leen_los_cuatro_datos_de_la_poliza(reglas: Reglas) -> None:
    assert leer_poliza("poliza.txt", POLIZA_107, reglas) == PolizaAdjunta(
        adjunto="poliza.txt",
        numero="45-44-101012345",
        contrato="CT-2026-021",
        tipos=["cumplimiento"],
        vigente_hasta=date(2027, 12, 31),
    )


def test_un_texto_que_no_es_poliza_no_se_lee(reglas: Reglas) -> None:
    assert leer_poliza("x.txt", "CONTRATO No. CT-1\nAmparo y vigencia", reglas) is None


def test_lo_que_no_dice_queda_vacio(reglas: Reglas) -> None:
    """Principio 2: sin número, sin contrato y sin vigencia, no se inventa nada."""
    poliza = leer_poliza("p.txt", "PÓLIZA DE SEGURO DE CALIDAD\nExpedida en Lima.", reglas)
    assert poliza == PolizaAdjunta("p.txt", None, None, ["calidad"], None)


# --- ¿Cubre el contrato? --------------------------------------------------------------
def _poliza(**cambios: object) -> PolizaAdjunta:
    datos: dict[str, object] = {
        "adjunto": "poliza.txt",
        "numero": "45-44-101012345",
        "contrato": "CT-2026-021",
        "tipos": ["cumplimiento"],
        "vigente_hasta": date(2027, 12, 31),
        **cambios,
    }
    return PolizaAdjunta(**datos)  # type: ignore[arg-type]  # datos armados para la prueba


def test_cubre_si_ampara_el_contrato_el_tipo_y_el_plazo() -> None:
    cobertura = evaluar_cobertura([_poliza()], _fila_modelo())
    assert cobertura is not None and cobertura.cubre
    assert cobertura.explicacion == (
        "la póliza 45-44-101012345 (poliza.txt) ampara cumplimiento hasta 2027-12-31: "
        "cubre lo que exige el CT-2026-021"
    )
    assert cobertura.adjuntos == ["poliza.txt"]


@pytest.mark.parametrize(
    ("poliza", "fila", "explicacion"),
    [
        (
            {"contrato": "CT-2026-999"},
            {},
            "la póliza adjunta (poliza.txt) no dice que ampare el CT-2026-021",
        ),
        (
            {"vigente_hasta": date(2027, 6, 30)},
            {},
            "la póliza adjunta no cubre todo: la de cumplimiento vence el 2027-06-30 y el "
            "contrato termina el 2027-08-31",
        ),
        (
            {},
            {"tipo_poliza": "cumplimiento;calidad"},
            "la póliza adjunta no cubre todo: no llegó la de calidad",
        ),
        (
            {"vigente_hasta": None},
            {},
            "la póliza adjunta no cubre todo: la de cumplimiento no dice hasta cuándo es "
            "vigente y el contrato termina el 2027-08-31",
        ),
    ],
)
def test_no_cubre_y_dice_por_que(
    poliza: dict[str, object], fila: dict[str, object], explicacion: str
) -> None:
    cobertura = evaluar_cobertura([_poliza(**poliza)], _fila_modelo(**fila))
    assert cobertura is not None and not cobertura.cubre
    assert cobertura.explicacion == explicacion


@pytest.mark.parametrize(
    ("polizas", "fila"),
    [
        ([], {}),  # no llegó póliza
        (  # no exige póliza
            [_poliza()],
            {"requiere_poliza": "false", "tipo_poliza": "", "estado_poliza": "no_aplica"},
        ),
        ([_poliza()], {"estado_poliza": "vigente"}),  # ya está vigente
    ],
)
def test_sin_nada_que_decir(polizas: list[PolizaAdjunta], fila: dict[str, object]) -> None:
    assert evaluar_cobertura(polizas, _fila_modelo(**fila)) is None


# --- De punta a punta, con las herramientas ------------------------------------------
def test_al_registrar_queda_pendiente_y_se_avisa_como_marcarla(ctx: Contexto) -> None:
    registro = _registrar(ctx, "msg-107")
    assert registro["accion"] == "insertar" and registro["estado_poliza"] == "pendiente"
    avisos = registro["avisos"]
    assert isinstance(avisos, list)
    assert (
        "el correo trae la póliza 45-44-101012345 (poliza.txt) ampara cumplimiento hasta "
        "2027-12-31: cubre lo que exige el CT-2026-021. La póliza quedó «pendiente»: si la "
        "analista lo acepta, confirme estado_poliza con contratos_confirmar_campo "
        "(decision aceptar) para marcarla vigente"
    ) in avisos
    assert _fila(ctx, "CT-2026-021")["estado_poliza"] == "pendiente"


def test_la_tarjeta_dice_que_cambia_y_por_que(ctx: Contexto) -> None:
    _registrar(ctx, "msg-107")
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    assert herramienta.describir(ACEPTAR_POLIZA, ctx).data == (
        "Se escribirá «vigente» en estado_poliza de CT-2026-021 (msg-107); el maestro dice "
        "«pendiente». Según el correo, la póliza 45-44-101012345 (poliza.txt) ampara "
        "cumplimiento hasta 2027-12-31: cubre lo que exige el CT-2026-021."
    )
    assert _fila(ctx, "CT-2026-021")["estado_poliza"] == "pendiente"  # la tarjeta no escribe


def test_aprobada_marca_vigente_archiva_la_poliza_y_deja_historial(ctx: Contexto) -> None:
    _registrar(ctx, "msg-107")
    resultado = _llamar(ctx, "contratos_confirmar_campo", **ACEPTAR_POLIZA)
    assert isinstance(resultado, dict)
    assert resultado["valor_anterior"] == "pendiente"
    assert resultado["valor_confirmado"] == "vigente"

    assert _fila(ctx, "CT-2026-021")["estado_poliza"] == "vigente"
    archivada = ctx.ruta_out(
        "sharepoint", "Contratos", "2026", "hotelera-del-caribe", "CT-2026-021_poliza_msg-107.txt"
    )
    assert archivada.read_text(encoding="utf-8") == POLIZA_107

    ruta = ctx.ruta_out("sharepoint", "historial.jsonl")
    ultima = json.loads(ruta.read_text(encoding="utf-8").splitlines()[-1])
    assert ultima["accion"] == "actualizar"
    assert ultima["cambios"] == [
        {"campo": "estado_poliza", "antes": "pendiente", "ahora": "vigente"}
    ]
    assert ultima["confirmados"] == ["estado_poliza"]
    assert ultima["por"] == "laura"

    # Las alertas ya no la cuentan como pendiente.
    alertas = _llamar(ctx, "contratos_alertas")
    assert isinstance(alertas, dict) and isinstance(alertas["alertas"], dict)
    pendientes = alertas["alertas"]["polizas_pendientes"]
    assert isinstance(pendientes, list)
    assert all(
        isinstance(p, dict) and p["id_contrato"] != "CT-2026-021" for p in pendientes
    )


def test_sin_aprobacion_no_cambia(ctx: Contexto) -> None:
    _registrar(ctx, "msg-107")
    resultado = REGISTRO.ejecutar("contratos_confirmar_campo", ACEPTAR_POLIZA, ctx)
    assert resultado.error is not None and "botón Aprobar" in resultado.error
    assert _fila(ctx, "CT-2026-021")["estado_poliza"] == "pendiente"


@pytest.mark.parametrize(
    ("preparar", "argumentos", "error"),
    [
        (
            False,
            ACEPTAR_POLIZA,
            "el estado de la póliza se confirma sobre el contrato ya registrado: "
            "registre primero msg-107",
        ),
        (
            True,
            {**ACEPTAR_POLIZA, "decision": "corregir", "valor": "vigente"},
            "estado_poliza solo se confirma aceptando lo que dice la póliza adjunta "
            "(decision aceptar); otro estado se cambia directamente en el maestro",
        ),
    ],
)
def test_lo_que_no_se_puede(
    ctx: Contexto, preparar: bool, argumentos: dict[str, object], error: str
) -> None:
    if preparar:
        _registrar(ctx, "msg-107")
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    assert herramienta.describir(argumentos, ctx).error == error


def test_un_contrato_sin_poliza_adjunta_no_se_puede_marcar(ctx: Contexto) -> None:
    """msg-101 exige póliza pero no la trae: nada respalda «vigente»."""
    _registrar(ctx, "msg-101")
    herramienta = REGISTRO.obtener("contratos_confirmar_campo")
    assert herramienta is not None
    argumentos = {**ACEPTAR_POLIZA, "mensaje_id": "msg-101"}
    assert herramienta.describir(argumentos, ctx).error == (
        "msg-101 no trae una póliza adjunta que cambie el estado de la póliza del "
        "CT-2026-018 (el maestro dice «pendiente»)"
    )
