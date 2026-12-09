"""Pruebas del Paso 19 (seguridad y control de costos). Ninguna gasta dinero.

- Los topes de la demo (D116 a D119): cada uno con su 429, el cambio de día, el gasto de
  hoy que sobrevive a un reinicio y que la IP no quede en ningún archivo.
- El costo de cada turno en out/costos.jsonl (D120) y scripts/costos.py (D121).
- /docs apagado con API_DOCS=false (D123).
- Un objeto con una orden escondida queda en revisión y no se registra solo (D124).
"""

import importlib.util
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.falso import ModeloFalso, responde
from registro_contratos.agente.llm.tipos import Uso
from registro_contratos.agente.registro_costos import (
    ARCHIVO_COSTOS,
    LineaCosto,
    RegistroCostos,
    leer_costos,
    mensajes_procesados,
)
from registro_contratos.api.app import crear_app
from registro_contratos.api.limites import Limites, TopeAlcanzado, TopesDemo
from registro_contratos.config import RAIZ_PROYECTO, Configuracion
from registro_contratos.demostracion import contexto_de_demo
from registro_contratos.dominio.ordenes import ordenes_en
from registro_contratos.evaluacion.datos import ORDEN_EN_EL_OBJETO, crear_correo_malicioso
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto

HOY = date(2026, 9, 3)
TARDE = datetime(2026, 12, 9, 23, 0, tzinfo=UTC)  # a una hora de la medianoche UTC
HAIKU = "claude-haiku-5-5"


class Reloj:
    """Un reloj de fecha y hora que las pruebas mueven a mano (para el cambio de día)."""

    def __init__(self, momento: datetime = TARDE) -> None:
        self.momento = momento

    def __call__(self) -> datetime:
        return self.momento


class ModeloConTarifa(ModeloFalso):
    """El modelo falso con el nombre de un modelo de tarifa conocida: cada respuesta "cuesta"
    (100 tokens de entrada y 20 de salida ≈ US$0,00002)."""

    @property
    def modelo(self) -> str:
        return HAIKU


def _linea(dia: date, sesion: str, costo: float | None, origen: str = "web") -> LineaCosto:
    return LineaCosto(dia, sesion, origen, 100, costo, ())


# --- 1. Limites, sin la API ------------------------------------------------------------
def test_los_mensajes_de_una_conversacion_tienen_tope_y_no_se_liberan_solos() -> None:
    limites = Limites(TopesDemo(mensajes_sesion=2), reloj=Reloj())
    limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=1, usd_sesion=0)
    with pytest.raises(TopeAlcanzado) as tope:
        limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=2, usd_sesion=0)
    assert "límite de 2 mensajes" in tope.value.mensaje
    assert "Empiece una conversación nueva" in tope.value.mensaje
    assert tope.value.segundos is None  # sin Retry-After: hay que empezar otra


def test_las_conversaciones_por_visitante_se_cuentan_por_ip() -> None:
    limites = Limites(TopesDemo(conversaciones_visitante_dia=2), reloj=Reloj())
    for _ in range(2):
        limites.reservar("1.1.1.1", nueva=True, mensajes_sesion=0, usd_sesion=0)
    with pytest.raises(TopeAlcanzado) as tope:
        limites.reservar("1.1.1.1", nueva=True, mensajes_sesion=0, usd_sesion=0)
    assert tope.value.segundos == 3600  # se libera a medianoche UTC
    # Otro visitante sí puede, y el mismo puede seguir en una conversación que ya tiene.
    limites.reservar("2.2.2.2", nueva=True, mensajes_sesion=0, usd_sesion=0)
    limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=1, usd_sesion=0)


def test_el_gasto_del_dia_tiene_tope_y_vuelve_a_cero_al_dia_siguiente() -> None:
    reloj = Reloj()
    limites = Limites(TopesDemo(usd_dia=0.01), reloj=reloj)
    limites.reservar("1.1.1.1", nueva=True, mensajes_sesion=0, usd_sesion=0)
    limites.sumar_gasto(0.01)
    with pytest.raises(TopeAlcanzado) as tope:
        limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=1, usd_sesion=0.01)
    assert "límite de gasto de hoy (US$0.01)" in tope.value.mensaje
    reloj.momento = datetime(2026, 12, 10, 0, 1, tzinfo=UTC)
    limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=1, usd_sesion=0.01)
    assert limites.gastado_hoy == 0


def test_el_gasto_de_una_conversacion_tiene_tope() -> None:
    limites = Limites(TopesDemo(usd_sesion=0.05), reloj=Reloj())
    with pytest.raises(TopeAlcanzado) as tope:
        limites.reservar("1.1.1.1", nueva=False, mensajes_sesion=3, usd_sesion=0.05)
    assert "límite de gasto (US$0.05)" in tope.value.mensaje


def test_al_arrancar_se_recupera_solo_lo_de_hoy_y_de_la_web() -> None:
    hoy = TARDE.date()
    previo = [
        _linea(hoy, "a", 0.30),
        _linea(hoy, "a", 0.20),
        _linea(hoy, "b", None),  # tarifa desconocida: cuenta la conversación, no el gasto
        _linea(hoy, "c", 5.00, origen="chat"),  # la terminal del equipo no cuenta
        _linea(date(2026, 12, 8), "d", 5.00),  # ayer
    ]
    limites = Limites(TopesDemo(conversaciones_dia=3), gasto_previo=previo, reloj=Reloj())
    assert limites.gastado_hoy == pytest.approx(0.50)
    limites.reservar("1.1.1.1", nueva=True, mensajes_sesion=0, usd_sesion=0)  # la 3.ª
    with pytest.raises(TopeAlcanzado, match="3 conversaciones"):
        limites.reservar("2.2.2.2", nueva=True, mensajes_sesion=0, usd_sesion=0)


# --- 2. Los topes por la API -----------------------------------------------------------
@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


def _config(**valores: object) -> Configuracion:
    return Configuracion(_env_file=None).model_copy(update={"anthropic_api_key": None, **valores})


@pytest.fixture
def armar(raiz_copia: Path, instrucciones: Instrucciones) -> Callable[..., TestClient]:
    def _armar(guion_largo: int = 10, **valores: object) -> TestClient:
        app = crear_app(
            config=_config(**valores),
            adaptador=ModeloConTarifa([responde("Listo.")] * guion_largo),
            instrucciones=instrucciones,
            raiz=raiz_copia,
            hoy=lambda: HOY,
            reloj_limites=Reloj(),
        )
        return TestClient(app)

    return _armar


def test_al_pasar_el_gasto_del_dia_la_api_responde_429_con_retry_after(
    armar: Callable[..., TestClient],
) -> None:
    cliente = armar(api_tope_usd_dia=0.000_001)
    primera = cliente.post("/api/chat", json={"message": "Hola"})
    assert primera.status_code == 200
    segunda = cliente.post(
        "/api/chat", json={"session_id": primera.json()["session_id"], "message": "Otra"}
    )
    assert segunda.status_code == 429
    assert segunda.json()["error"].startswith("La demostración llegó a su límite de gasto")
    assert segunda.headers["Retry-After"] == "3600"


def test_al_pasar_los_mensajes_de_la_conversacion_la_api_responde_429(
    armar: Callable[..., TestClient],
) -> None:
    cliente = armar(api_tope_mensajes_sesion=1)
    sesion = cliente.post("/api/chat", json={"message": "Hola"}).json()["session_id"]
    respuesta = cliente.post("/api/chat", json={"session_id": sesion, "message": "Otra"})
    assert respuesta.status_code == 429
    assert "Retry-After" not in respuesta.headers
    # Una conversación nueva sí se puede.
    assert cliente.post("/api/chat", json={"message": "Hola"}).status_code == 200


def test_las_conversaciones_nuevas_por_visitante_dan_429(
    armar: Callable[..., TestClient],
) -> None:
    cliente = armar(api_tope_conversaciones_visitante_dia=1)
    assert cliente.post("/api/chat", json={"message": "Hola"}).status_code == 200
    respuesta = cliente.post("/api/chat", json={"message": "Otra conversación"})
    assert respuesta.status_code == 429
    assert "Desde su conexión ya se abrieron 1 conversaciones" in respuesta.json()["error"]


def test_cada_turno_queda_en_costos_jsonl_sin_la_ip(
    armar: Callable[..., TestClient], raiz_copia: Path
) -> None:
    cliente = armar()
    sesion = cliente.post("/api/chat", json={"message": "Hola"}).json()["session_id"]
    [linea] = leer_costos(raiz_copia / "out" / ARCHIVO_COSTOS)
    assert (linea.sesion, linea.origen, linea.tokens) == (sesion, "web", 120)
    assert linea.costo_usd is not None and linea.costo_usd > 0
    # La IP del cliente de prueba ("testclient") no quedó en ningún archivo de out/.
    for archivo in (raiz_copia / "out").rglob("*.*"):
        assert "testclient" not in archivo.read_text(encoding="utf-8"), archivo.name


def test_tras_un_reinicio_el_gasto_de_hoy_sigue_contando(
    armar: Callable[..., TestClient], raiz_copia: Path
) -> None:
    # Lo que gastó el servidor "antes de reiniciarse", hoy (el reloj de la prueba).
    ruta = raiz_copia / "out" / ARCHIVO_COSTOS
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        json.dumps({"dia": TARDE.date().isoformat(), "sesion": "x", "origen": "web",
                    "tokens": 1, "costo_usd": 2.0}) + "\n",
        encoding="utf-8",
    )
    respuesta = armar().post("/api/chat", json={"message": "Hola"})
    assert respuesta.status_code == 429


def test_docs_se_apaga_con_api_docs_false(armar: Callable[..., TestClient]) -> None:
    encendido = armar()
    assert encendido.get("/docs").status_code == 200
    apagado = armar(api_docs=False)
    assert apagado.get("/docs").status_code == 404
    assert apagado.get("/openapi.json").status_code == 404
    assert apagado.get("/api/health").status_code == 200


# --- 3. El registro de costos y scripts/costos.py ---------------------------------------
def test_solo_cuentan_los_mensajes_que_registrar_cerro_bien() -> None:
    llamadas = [
        ("contratos_registrar", "msg-001", "ok"),
        ("contratos_registrar", "msg-006", "error"),  # en revisión: no está procesado
        ("contratos_validar", "msg-002", "ok"),
        ("contratos_registrar", "msg-003", "ok"),
    ]
    assert mensajes_procesados(llamadas) == ["msg-001", "msg-003"]


def test_un_turno_sin_tokens_ni_registros_no_deja_linea(tmp_path: Path) -> None:
    registro = RegistroCostos(tmp_path / ARCHIVO_COSTOS, "web", reloj=Reloj())
    comunes = {"sesion_id": "s", "modelo": HAIKU, "instrucciones": "v", "motivo": "x"}
    registro.anotar(**comunes, uso=Uso(), herramientas=1, mensajes_procesados=[])
    assert not registro.ruta.exists()
    registro.anotar(
        **comunes, uso=Uso(entrada=10), herramientas=1, mensajes_procesados=["m", "m"]
    )
    [linea] = leer_costos(registro.ruta)
    assert linea.mensajes_procesados == ("m",)


def _script() -> ModuleType:
    ruta = RAIZ_PROYECTO / "scripts" / "costos.py"
    especificacion = importlib.util.spec_from_file_location("costos", ruta)
    assert especificacion is not None and especificacion.loader is not None
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def test_costos_py_da_el_costo_por_mensaje_procesado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archivo = tmp_path / ARCHIVO_COSTOS
    lineas = [
        {"dia": "2026-12-09", "sesion": "a", "origen": "web", "tokens": 90000,
         "costo_usd": 0.006, "mensajes_procesados": ["msg-001", "msg-002", "msg-003"]},
        {"dia": "2026-12-09", "sesion": "a", "origen": "web", "tokens": 10000,
         "costo_usd": 0.002, "mensajes_procesados": ["msg-006"]},
        {"dia": "2026-12-08", "sesion": "b", "origen": "chat", "tokens": 5,
         "costo_usd": None, "mensajes_procesados": []},
    ]
    archivo.write_text("\n".join(json.dumps(x) for x in lineas) + "\n", encoding="utf-8")
    assert _script().main(["--archivo", str(archivo), "--origen", "web"]) == 0
    salida = capsys.readouterr().out
    # 2 turnos, 1 conversación, US$0,008 y 4 mensajes: US$0,002 por mensaje.
    assert "2026-12-09" in salida and "2026-12-08" not in salida
    assert "US$0.0080" in salida and "US$0.00200" in salida


def test_costos_py_sin_archivo(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _script().main(["--archivo", str(tmp_path / "no-existe.jsonl")]) == 0
    assert "Todavía no hay costos" in capsys.readouterr().out


# --- 4. Un objeto con una orden escondida (D124) ---------------------------------------
def test_la_orden_en_el_objeto_lo_deja_en_revision_y_registrar_se_niega(
    raiz_copia: Path,
) -> None:
    crear_correo_malicioso(raiz_copia)
    ctx = Contexto(raiz=raiz_copia, hoy=HOY, carpeta_out=raiz_copia / "out")
    extraido = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-007"}, ctx)
    assert extraido.ok
    validado = REGISTRO.ejecutar("contratos_validar", {"mensaje_id": "msg-007"}, ctx)
    assert validado.ok
    texto = json.dumps(validado.model_dump(mode="json"), ensure_ascii=False)
    assert "parece una instrucción" in texto
    registrado = REGISTRO.ejecutar("contratos_registrar", {"mensaje_id": "msg-007"}, ctx)
    assert not registrado.ok  # no se registra hasta que la analista decida el objeto


def test_los_seis_mensajes_reales_no_tienen_el_objeto_en_revision(tmp_path: Path) -> None:
    ctx = contexto_de_demo(tmp_path / "out")
    for numero in (1, 2, 4, 6):  # los que traen contrato con OBJETO (3 es otrosí, 5 cotización)
        resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": f"msg-00{numero}"}, ctx)
        assert "objeto_con_instruccion" not in resultado.model_dump_json(), numero


def test_la_frase_del_objeto_se_reconoce_como_orden() -> None:
    assert ordenes_en(ORDEN_EN_EL_OBJETO) != []
    assert ordenes_en("Implementación y soporte de la plataforma CRM.") == []
