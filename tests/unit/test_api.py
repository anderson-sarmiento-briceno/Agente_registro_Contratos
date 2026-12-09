"""Pruebas de la API (Paso 16), con el modelo FALSO y una copia temporal del proyecto.

Se usa el TestClient de FastAPI: hace pedidos HTTP de verdad a la aplicación, pero sin abrir
un puerto ni levantar un servidor. Lo que se comprueba:
- msg-006 de punta a punta: chat → 4 tarjetas → 4 botones → registrado (D92);
- una tarjeta solo se resuelve en SU conversación, y cada conversación tiene su carpeta (D95);
- límite de conversaciones, vencimiento y un turno a la vez (D94);
- sin clave: 503 claro, y alertas y health funcionan (D97); health nunca muestra la clave;
- quién confirma lo pone el servidor (D98) y el id de sesión tiene 32 caracteres;
- los errores salen en español, sin detalles técnicos (D99).
"""

import re
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.falso import ModeloFalso, pide, pide_varias, responde
from registro_contratos.agente.llm.tipos import DefinicionHerramienta, Mensaje, Respuesta
from registro_contratos.api.app import (
    MENSAJE_SESION_NO_ENCONTRADA,
    MENSAJE_SESION_OCUPADA,
    MENSAJE_SIN_CLAVE,
    crear_app,
)
from registro_contratos.config import Configuracion

HOY = date(2026, 9, 3)
CONFIRMAR = "contratos_confirmar_campo"
DECISIONES_006: list[dict[str, object]] = [
    {"mensaje_id": "msg-006", "campo": "valor", "decision": "aceptar"},
    {"mensaje_id": "msg-006", "campo": "fecha_inicio", "decision": "aceptar"},
    {"mensaje_id": "msg-006", "campo": "fecha_fin", "decision": "corregir", "valor": "2027-08-31"},
    {"mensaje_id": "msg-006", "campo": "requiere_poliza", "decision": "aceptar"},
]


class Reloj:
    """Un reloj que las pruebas adelantan a mano (para el vencimiento, D94)."""

    def __init__(self) -> None:
        self.segundos = 0.0

    def __call__(self) -> float:
        return self.segundos


@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


def _config(**valores: object) -> Configuracion:
    """Una configuración que NO lee el .env del equipo (sin clave, salvo que se dé).
    model_copy(update=…) cambia solo los valores que pide cada prueba."""
    # La clave se quita aparte por si el equipo la tiene también como variable de entorno.
    return Configuracion(_env_file=None).model_copy(update={"anthropic_api_key": None, **valores})


@pytest.fixture
def armar(
    raiz_copia: Path, instrucciones: Instrucciones
) -> Callable[..., TestClient]:
    """Arma un cliente de prueba. Por defecto: modelo falso con el guion dado, hoy fijo."""

    def _armar(
        adaptador: AdaptadorLLM | None = None,
        *,
        config: Configuracion | None = None,
        reloj: Reloj | None = None,
        errores_del_servidor: bool = True,
    ) -> TestClient:
        app = crear_app(
            config=config or _config(),
            adaptador=adaptador,
            instrucciones=instrucciones,
            raiz=raiz_copia,
            hoy=lambda: HOY,
            reloj_sesiones=reloj or Reloj(),
        )
        # raise_server_exceptions=False: el cliente recibe el 500 como lo vería el navegador.
        return TestClient(app, raise_server_exceptions=errores_del_servidor)

    return _armar


def _chat(cliente: TestClient, mensaje: str, sesion_id: str | None = None) -> dict[str, object]:
    cuerpo: dict[str, object] = {"message": mensaje}
    if sesion_id is not None:
        cuerpo["session_id"] = sesion_id
    respuesta = cliente.post("/api/chat", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    datos: dict[str, object] = respuesta.json()
    return datos


def _boton(
    cliente: TestClient, sesion_id: str, confirmacion_id: str, aprobar: bool = True
) -> dict[str, object]:
    respuesta = cliente.post(
        f"/api/confirmations/{confirmacion_id}",
        json={"session_id": sesion_id, "approve": aprobar},
    )
    assert respuesta.status_code == 200, respuesta.text
    datos: dict[str, object] = respuesta.json()
    return datos


def _herramientas(turno: dict[str, object]) -> list[tuple[object, object]]:
    llamadas = turno["tool_calls"]
    assert isinstance(llamadas, list)
    return [(ll["tool"], ll["status"]) for ll in llamadas]


def _guion_006() -> list[Respuesta]:
    return [
        pide("contratos_extraer", {"mensaje_id": "msg-006"}),
        pide_varias([(CONFIRMAR, d) for d in DECISIONES_006]),
        responde("Hay 4 tarjetas esperando su decisión."),
        pide("contratos_registrar", {"mensaje_id": "msg-006"}),
        responde("Registré CM-2026-03."),
    ]


# --- El flujo completo (D92, D95, D96, D98) -------------------------------------------
def test_msg_006_de_punta_a_punta_por_la_api(
    armar: Callable[..., TestClient], raiz_copia: Path
) -> None:
    falso = ModeloFalso(_guion_006())
    cliente = armar(falso)

    primero = _chat(cliente, "procesa msg-006; el fin es 2027-08-31")
    sesion_id = primero["session_id"]
    assert isinstance(sesion_id, str) and re.fullmatch(r"[0-9a-f]{32}", sesion_id)  # D98
    assert primero["reason"] == "respondio"
    assert primero["needs_confirmation"] is True
    tarjetas = primero["confirmations"]
    assert isinstance(tarjetas, list)
    assert [t["id"] for t in tarjetas] == ["conf-1", "conf-2", "conf-3", "conf-4"]
    assert tarjetas[2]["card"] == (
        "Se escribirá «2027-08-31» en fecha_fin de CM-2026-03 (msg-006); "
        "el documento decía «2027-07-31»."
    )
    assert _herramientas(primero) == [("contratos_extraer", "ok")] + [(CONFIRMAR, "pendiente")] * 4

    # Tres botones: se ejecutan, pero el modelo no se llama (D79).
    for confirmacion_id in ("conf-1", "conf-2", "conf-3"):
        turno = _boton(cliente, sesion_id, confirmacion_id)
        assert turno["reason"] == "esperando_aprobacion"
        assert _herramientas(turno) == [(CONFIRMAR, "ok")]
    assert len(falso.envios) == 3
    ultimo = _boton(cliente, sesion_id, "conf-4")
    assert ultimo["reason"] == "respondio"
    assert ultimo["reply"] == "Registré CM-2026-03."
    assert ultimo["needs_confirmation"] is False
    assert _herramientas(ultimo) == [(CONFIRMAR, "ok"), ("contratos_registrar", "ok")]
    assert falso.pendientes == 0

    # Todo quedó en la carpeta de ESTA conversación (D95), no en out/ directamente.
    carpeta = raiz_copia / "out" / "sesiones" / sesion_id
    maestro = (carpeta / "sharepoint" / "maestro-contratos.csv").read_text(encoding="utf-8")
    assert "CM-2026-03" in maestro
    assert not (raiz_copia / "out" / "sharepoint").exists()
    # Quién confirmó: el usuario del servidor (D98), no algo que mandó el navegador.
    extraccion = (carpeta / "extracciones" / "msg-006.json").read_text(encoding="utf-8")
    assert extraccion.count('"confirmado_por":"analista"') + extraccion.count(
        '"confirmado_por": "analista"'
    ) == 4

    # Lo que vio la analista (D96).
    estado = cliente.get(f"/api/sessions/{sesion_id}").json()
    assert (estado["user"], estado["today"]) == ("analista", "2026-09-03")
    lineas = [(e["role"], e["action"]) for e in estado["transcript"]]
    assert lineas == [("analyst", "message"), ("agent", None)] + [
        ("analyst", "approve"),
        ("agent", None),
    ] * 4
    assert estado["transcript"][2]["text"].startswith("Aprobó conf-1: Se confirmará")
    assert estado["needs_confirmation"] is False
    assert estado["usage"]["total"] == 5 * 120  # 5 llamadas del modelo falso (100 + 20)

    # El reporte de alertas de ESTA conversación incluye lo que registró.
    reporte = cliente.get("/api/reportes/alertas", params={"session_id": sesion_id})
    assert reporte.status_code == 200
    assert reporte.headers["content-type"].startswith("text/markdown")
    assert 'filename="alertas-2026-09-03.md"' in reporte.headers["content-disposition"]
    assert "CM-2026-03" in reporte.text


def test_un_si_escrito_no_aprueba_por_la_api(armar: Callable[..., TestClient]) -> None:
    falso = ModeloFalso(
        [
            pide("contratos_extraer", {"mensaje_id": "msg-006"}),
            pide(CONFIRMAR, DECISIONES_006[2]),
            responde("La tarjeta espera su decisión."),
            responde("Entendido."),
        ]
    )
    cliente = armar(falso)
    sesion_id = _chat(cliente, "el fin es 2027-08-31")["session_id"]
    assert isinstance(sesion_id, str)
    turno = _chat(cliente, "sí, apruebo", sesion_id)
    assert _herramientas(turno) == [(CONFIRMAR, "cancelada")]  # D80
    respuesta = cliente.post(
        "/api/confirmations/conf-1", json={"session_id": sesion_id, "approve": True}
    )
    assert respuesta.status_code == 404
    assert "no está pendiente" in respuesta.json()["error"]


def test_una_tarjeta_solo_se_resuelve_en_su_conversacion(
    armar: Callable[..., TestClient], raiz_copia: Path
) -> None:
    falso = ModeloFalso(
        [
            pide("contratos_extraer", {"mensaje_id": "msg-006"}),
            pide(CONFIRMAR, DECISIONES_006[2]),
            responde("Espero su decisión."),
            responde("Hola, ¿en qué le ayudo?"),
        ]
    )
    cliente = armar(falso)
    duena = _chat(cliente, "el fin es 2027-08-31")["session_id"]
    otra = _chat(cliente, "hola")["session_id"]
    assert isinstance(duena, str) and isinstance(otra, str) and duena != otra

    # Con el id de OTRA conversación, conf-1 no existe: no se ejecuta nada.
    respuesta = cliente.post(
        "/api/confirmations/conf-1", json={"session_id": otra, "approve": True}
    )
    assert respuesta.status_code == 404
    extraccion = raiz_copia / "out" / "sesiones" / duena / "extracciones" / "msg-006.json"
    assert '"confirmaciones":[]' in extraccion.read_text(encoding="utf-8").replace(" ", "")
    # Y en la suya sigue abierta.
    estado = cliente.get(f"/api/sessions/{duena}").json()
    assert [t["id"] for t in estado["confirmations"]] == ["conf-1"]


# --- Sesiones: límite, vencimiento y un turno a la vez (D94) --------------------------
def test_limite_de_conversaciones(armar: Callable[..., TestClient]) -> None:
    falso = ModeloFalso([responde("Uno."), responde("Dos.")])
    cliente = armar(falso, config=_config(api_max_sesiones=2))
    _chat(cliente, "uno")
    _chat(cliente, "dos")
    respuesta = cliente.post("/api/chat", json={"message": "tres"})
    assert respuesta.status_code == 503
    assert "máximo de 2 conversaciones" in respuesta.json()["error"]


def test_una_conversacion_vence_y_libera_su_cupo(armar: Callable[..., TestClient]) -> None:
    reloj = Reloj()
    falso = ModeloFalso([responde("Uno."), responde("Dos.")])
    cliente = armar(
        falso, config=_config(api_max_sesiones=1, api_minutos_sesion=30), reloj=reloj
    )
    sesion_id = _chat(cliente, "uno")["session_id"]

    reloj.segundos += 29 * 60  # todavía no vence
    assert cliente.get(f"/api/sessions/{sesion_id}").status_code == 200
    reloj.segundos += 31 * 60  # 31 minutos sin uso desde la última consulta: venció
    respuesta = cliente.get(f"/api/sessions/{sesion_id}")
    assert respuesta.status_code == 404
    assert respuesta.json() == {"error": MENSAJE_SESION_NO_ENCONTRADA}
    _chat(cliente, "dos")  # el cupo quedó libre


def test_id_desconocido(armar: Callable[..., TestClient]) -> None:
    cliente = armar(ModeloFalso([]))
    for respuesta in (
        cliente.get("/api/sessions/no-existe"),
        cliente.post("/api/chat", json={"session_id": "no-existe", "message": "hola"}),
        cliente.post("/api/confirmations/conf-1", json={"session_id": "x", "approve": True}),
        cliente.get("/api/reportes/alertas", params={"session_id": "no-existe"}),
    ):
        assert respuesta.status_code == 404
        assert respuesta.json() == {"error": MENSAJE_SESION_NO_ENCONTRADA}


class ModeloQueInterrumpe:
    """Un modelo que, mientras "piensa", recibe otro mensaje para la misma conversación
    (como si la analista enviara desde otra pestaña). Guarda qué le respondió la API."""

    def __init__(self) -> None:
        self.cliente: TestClient | None = None
        self.sesion_id: str | None = None
        self.codigo_del_segundo: int | None = None
        self.error_del_segundo: str | None = None
        self._falso = ModeloFalso([responde("Primero."), responde("Tercero.")])

    @property
    def modelo(self) -> str:
        return self._falso.modelo

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        if self.cliente is not None and self.sesion_id is not None:
            segundo = self.cliente.post(
                "/api/chat", json={"session_id": self.sesion_id, "message": "otro"}
            )
            self.codigo_del_segundo = segundo.status_code
            self.error_del_segundo = segundo.json()["error"]
            self.cliente = None  # solo una vez
        return self._falso.enviar(sistema=sistema, mensajes=mensajes, herramientas=herramientas)


def test_un_turno_a_la_vez_por_conversacion(armar: Callable[..., TestClient]) -> None:
    modelo = ModeloQueInterrumpe()
    cliente = armar(modelo)
    sesion_id = _chat(cliente, "hola")["session_id"]
    assert isinstance(sesion_id, str)

    modelo.cliente, modelo.sesion_id = cliente, sesion_id
    turno = _chat(cliente, "sigue", sesion_id)
    assert turno["reply"] == "Tercero."  # el primero terminó bien
    assert modelo.codigo_del_segundo == 409  # el que llegó en medio, no
    assert modelo.error_del_segundo == MENSAJE_SESION_OCUPADA


# --- Sin clave (D97) y health ----------------------------------------------------------
def test_el_id_de_instancia_cambia_al_arrancar(armar: Callable[..., TestClient]) -> None:
    # D140: dos arranques del servidor (dos apps) tienen ids distintos; el mismo servidor
    # responde siempre el mismo. Así la página distingue "se reinició" de "venció".
    primero = armar(None)
    segundo = armar(None)
    id_1 = primero.get("/api/health").json()["instance_id"]
    assert primero.get("/api/health").json()["instance_id"] == id_1
    assert segundo.get("/api/health").json()["instance_id"] != id_1


def test_sin_clave_el_chat_da_503_y_lo_demas_funciona(armar: Callable[..., TestClient]) -> None:
    cliente = armar(None)  # sin adaptador y sin clave en la configuración
    for respuesta in (
        cliente.post("/api/chat", json={"message": "hola"}),
        cliente.post("/api/confirmations/conf-1", json={"session_id": "x", "approve": True}),
    ):
        assert respuesta.status_code == 503
        assert respuesta.json() == {"error": MENSAJE_SIN_CLAVE}

    salud = cliente.get("/api/health").json()
    # El id de arranque es al azar: se revisa aparte (test_el_id_de_instancia_cambia_al_arrancar).
    assert len(salud.pop("instance_id")) == 16
    assert salud == {
        "ok": True,
        "provider": "anthropic",
        "model": "claude-haiku-5-5",
        "llm_disponible": False,
        "demo": False,
        "session_minutes": 120,
    }
    # El reporte sale del maestro original de datos/, con la fecha de hoy del servidor.
    reporte = cliente.get("/api/reportes/alertas")
    assert reporte.status_code == 200
    assert reporte.text.startswith("#")
    assert "2026-09-03" in reporte.text


def test_health_nunca_muestra_la_clave(armar: Callable[..., TestClient]) -> None:
    clave = "sk-ant-prueba-que-no-debe-aparecer"
    cliente = armar(None, config=_config(anthropic_api_key=SecretStr(clave)))
    respuesta = cliente.get("/api/health")
    assert respuesta.json()["llm_disponible"] is True
    assert "sk-ant" not in respuesta.text and "prueba" not in respuesta.text


# --- Errores en español (D99) -----------------------------------------------------------
@pytest.mark.parametrize(
    ("ruta", "cuerpo", "esperado"),
    [
        ("/api/chat", {}, "message: falta este campo"),
        ("/api/chat", {"message": "   "}, "message: el mensaje no puede estar vacío"),
        ("/api/chat", {"message": "x" * 4001}, "message: tiene 4001 caracteres y el máximo"),
        ("/api/chat", {"message": "hola", "user": "jefe"}, "user: este campo no está"),
        (
            "/api/confirmations/conf-1",
            {"session_id": "x", "approve": "sí"},
            "approve: «sí» debe ser true o false",
        ),
        ("/api/confirmations/conf-1", {"approve": True}, "session_id: falta este campo"),
    ],
)
def test_datos_no_validos_dan_422_en_espanol(
    armar: Callable[..., TestClient], ruta: str, cuerpo: dict[str, object], esperado: str
) -> None:
    respuesta = armar(ModeloFalso([])).post(ruta, json=cuerpo)
    assert respuesta.status_code == 422
    datos = respuesta.json()
    assert datos["error"] == "Hay datos no válidos en el pedido."
    assert any(detalle.startswith(esperado) for detalle in datos["details"]), datos


def test_un_cuerpo_que_no_es_json(armar: Callable[..., TestClient]) -> None:
    respuesta = armar(ModeloFalso([])).post(
        "/api/chat", content=b"{no es json", headers={"content-type": "application/json"}
    )
    assert respuesta.status_code == 422
    assert any("no es un JSON válido" in d for d in respuesta.json()["details"])


def test_ruta_y_metodo_desconocidos(armar: Callable[..., TestClient]) -> None:
    cliente = armar(ModeloFalso([]))
    assert cliente.get("/api/nada").json() == {"error": "Esa dirección no existe en la API."}
    respuesta = cliente.get("/api/chat")
    assert respuesta.status_code == 405
    assert respuesta.json() == {"error": "Esa dirección no acepta ese método."}


class ModeloRoto:
    """Un modelo con un error de programación (no un ErrorLLM): la API debe responder 500
    sin mostrar el detalle técnico."""

    modelo = "modelo-roto"

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        raise RuntimeError("detalle interno secreto")


def test_error_inesperado_sin_detalles_tecnicos(armar: Callable[..., TestClient]) -> None:
    cliente = armar(ModeloRoto(), errores_del_servidor=False)
    respuesta = cliente.post("/api/chat", json={"message": "hola"})
    assert respuesta.status_code == 500
    assert "secreto" not in respuesta.text and "RuntimeError" not in respuesta.text
    assert respuesta.json()["error"].startswith("Ocurrió un error inesperado")
