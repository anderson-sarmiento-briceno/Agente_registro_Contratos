"""Pruebas del adaptador real de Anthropic (Paso 11), SIN red y sin gastar.

Se usa el cliente verdadero del SDK, pero con un transporte falso (httpx2.MockTransport):
en vez de salir a internet, cada petición llega a una función de la prueba, que la anota
y devuelve una respuesta escrita a mano con el mismo formato que la de la API. Así se
prueba lo que de verdad se enviaría y cómo se interpreta lo que vuelve."""

import json
from collections.abc import Callable

import anthropic
import httpx2
import pytest
from anthropic.types import Message

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.llm.adaptador import AdaptadorLLM, definiciones_de
from registro_contratos.agente.llm.proveedor_anthropic import (
    ProveedorAnthropic,
    mensajes_para_api,
    respuesta_desde_api,
)
from registro_contratos.agente.llm.tipos import (
    BloqueOpaco,
    ErrorLLM,
    Mensaje,
    ResultadoHerramienta,
    Texto,
)
from registro_contratos.config import Configuracion, Esfuerzo
from registro_contratos.herramientas.base import REGISTRO

MODELO = "claude-haiku-5-5"
RAZONAMIENTO = {"type": "thinking", "thinking": "", "signature": "firma-abc"}
RESPUESTA_CON_HERRAMIENTA: dict[str, object] = {
    "id": "msg_01",
    "type": "message",
    "role": "assistant",
    "model": MODELO,
    "content": [
        RAZONAMIENTO,
        {"type": "text", "text": "Reviso el buzón."},
        {"type": "tool_use", "id": "toolu_01", "name": "contratos_leer_buzon", "input": {}},
    ],
    "stop_reason": "tool_use",
    "stop_sequence": None,
    "usage": {
        "input_tokens": 1200,
        "output_tokens": 45,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 3000,
    },
}

Manejador = Callable[[httpx2.Request], httpx2.Response]


class ApiFalsa:
    """Hace de servidor de Anthropic: anota cada petición y responde lo indicado."""

    def __init__(self, estado: int = 200, cuerpo: object = RESPUESTA_CON_HERRAMIENTA) -> None:
        self.estado = estado
        self.cuerpo = cuerpo
        self.peticiones: list[dict[str, object]] = []

    def __call__(self, peticion: httpx2.Request) -> httpx2.Response:
        self.peticiones.append(json.loads(peticion.content))
        return httpx2.Response(
            self.estado, json=self.cuerpo, headers={"request-id": "req_prueba"}
        )

    @property
    def ultima(self) -> dict[str, object]:
        return self.peticiones[-1]


def _proveedor(manejador: Manejador, esfuerzo: Esfuerzo | None = None) -> ProveedorAnthropic:
    cliente = anthropic.Anthropic(
        api_key="clave-de-prueba",  # no es una clave real: la petición nunca sale
        max_retries=0,  # sin reintentos: la prueba ve el primer error
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(manejador)),
    )
    return ProveedorAnthropic(cliente=cliente, modelo=MODELO, esfuerzo=esfuerzo)


def _enviar(proveedor: ProveedorAnthropic, mensajes: list[Mensaje] | None = None) -> None:
    proveedor.enviar(
        sistema="Eres el asistente.",
        mensajes=mensajes or [Mensaje.del_usuario("¿Qué hay en el buzón?")],
        herramientas=definiciones_de(REGISTRO),
    )


# --- Lo que se envía -----------------------------------------------------------------
def test_cumple_el_protocolo() -> None:
    adaptador: AdaptadorLLM = _proveedor(ApiFalsa())
    assert adaptador.modelo == MODELO


def test_envia_modelo_prompt_herramientas_y_cache() -> None:
    api = ApiFalsa()
    _enviar(_proveedor(api))
    cuerpo = api.ultima
    assert cuerpo["model"] == MODELO
    assert cuerpo["max_tokens"] == 16_000
    assert cuerpo["system"] == "Eres el asistente."
    assert cuerpo["cache_control"] == {"type": "ephemeral"}  # caché automática (D59)
    assert cuerpo["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "¿Qué hay en el buzón?"}]}
    ]
    herramientas = cuerpo["tools"]
    assert isinstance(herramientas, list)
    assert [h["name"] for h in herramientas] == [d.nombre for d in definiciones_de(REGISTRO)]
    assert herramientas[1]["input_schema"]["required"] == ["mensaje_id"]
    assert all("strict" not in h for h in herramientas)  # D62
    # Sin esfuerzo configurado decide el proveedor; y nunca se manda `thinking`.
    assert "output_config" not in cuerpo
    assert "thinking" not in cuerpo


def test_envia_el_esfuerzo_si_esta_configurado() -> None:
    api = ApiFalsa()
    _enviar(_proveedor(api, esfuerzo="low"))
    assert api.ultima["output_config"] == {"effort": "low"}


# --- Lo que vuelve -------------------------------------------------------------------
def test_traduce_la_respuesta_a_nuestros_tipos() -> None:
    api = ApiFalsa()
    proveedor = _proveedor(api)
    respuesta = proveedor.enviar(
        sistema="", mensajes=[Mensaje.del_usuario("hola")], herramientas=[]
    )
    assert respuesta.motivo_fin == "herramientas"
    assert respuesta.texto == "Reviso el buzón."
    [llamada] = respuesta.llamadas
    assert (llamada.id, llamada.nombre, llamada.argumentos) == (
        "toolu_01",
        "contratos_leer_buzon",
        {},
    )
    # El razonamiento queda como bloque opaco, idéntico al que llegó (D57).
    assert respuesta.bloques[0] == BloqueOpaco(proveedor="anthropic", datos=RAZONAMIENTO)
    assert respuesta.uso.entrada == 1200
    assert respuesta.uso.salida == 45
    assert respuesta.uso.cache_escrita == 3000
    assert respuesta.modelo == MODELO
    assert respuesta.id_solicitud == "req_prueba"
    # Sin prompt ni herramientas, esos campos no se envían.
    assert "system" not in api.ultima
    assert "tools" not in api.ultima


def test_el_historial_se_reenvia_exactamente_como_llego() -> None:
    """La API exige que el razonamiento y las llamadas vuelvan sin cambios (D57)."""
    api = ApiFalsa()
    proveedor = _proveedor(api)
    pregunta = Mensaje.del_usuario("¿Qué hay en el buzón?")
    primera = proveedor.enviar(sistema="s", mensajes=[pregunta], herramientas=[])
    resultados = Mensaje.con_resultados(
        [ResultadoHerramienta(llamada_id="toolu_01", contenido='{"ok": true}')]
    )
    proveedor.enviar(
        sistema="s", mensajes=[pregunta, primera.como_mensaje(), resultados], herramientas=[]
    )
    enviados = api.ultima["messages"]
    assert isinstance(enviados, list)
    _, asistente, usuario = enviados
    assert asistente == {"role": "assistant", "content": RESPUESTA_CON_HERRAMIENTA["content"]}
    assert usuario == {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "toolu_01",
                "content": '{"ok": true}',
                "is_error": False,
            }
        ],
    }


def test_un_mensaje_de_sistema_va_con_el_rol_system() -> None:
    """La fecha de la sesión (D70) viaja como mensaje del operador, no como del usuario."""
    mensajes = [Mensaje.del_usuario("hola"), Mensaje.del_sistema("Fecha de hoy: 2026-09-03.")]
    assert mensajes_para_api(mensajes)[1] == {
        "role": "system",
        "content": "Fecha de hoy: 2026-09-03.",
    }


def test_los_bloques_opacos_de_otro_proveedor_no_se_envian() -> None:
    mensaje = Mensaje(
        rol="asistente",
        bloques=[BloqueOpaco(proveedor="otro", datos={"x": 1}), Texto(texto="hola")],
    )
    assert mensajes_para_api([mensaje]) == [
        {"role": "assistant", "content": [{"type": "text", "text": "hola"}]}
    ]


@pytest.mark.parametrize(
    ("motivo_api", "motivo"),
    [
        ("end_turn", "fin"),
        ("stop_sequence", "fin"),
        ("tool_use", "herramientas"),
        ("max_tokens", "tope_tokens"),
        ("refusal", "rechazo"),
        ("pause_turn", "pausa"),
        ("model_context_window_exceeded", "contexto_lleno"),
        (None, "fin"),
    ],
)
def test_motivo_de_fin_en_nuestras_palabras(motivo_api: str | None, motivo: str) -> None:
    mensaje = Message.model_validate({**RESPUESTA_CON_HERRAMIENTA, "stop_reason": motivo_api})
    assert respuesta_desde_api(mensaje).motivo_fin == motivo


# --- Errores traducidos (D61) --------------------------------------------------------
def _error(tipo: str, codigo: str | None = None) -> dict[str, object]:
    detalle: dict[str, object] = {"type": tipo, "message": "texto en inglés"}
    if codigo:
        detalle["details"] = {"error_code": codigo}
    return {"type": "error", "error": detalle}


@pytest.mark.parametrize(
    ("estado", "cuerpo", "causa", "reintentable"),
    [
        (400, _error("invalid_request_error"), "peticion", False),
        (401, _error("authentication_error"), "credenciales", False),
        (402, _error("billing_error"), "facturacion", False),
        (403, _error("permission_error"), "permiso", False),
        (404, _error("not_found_error"), "modelo", False),
        (413, _error("request_too_large"), "tamano", False),
        (429, _error("rate_limit_error"), "limite", True),
        (429, _error("rate_limit_error", "enforced_spend_limit_reached"), "tope_gasto", False),
        (500, _error("api_error"), "proveedor", True),
        (529, _error("overloaded_error"), "sobrecarga", True),
        (418, _error("raro"), "proveedor", False),
    ],
)
def test_cada_error_de_la_api_se_traduce_al_espanol(
    estado: int, cuerpo: dict[str, object], causa: str, reintentable: bool
) -> None:
    with pytest.raises(ErrorLLM) as error:
        _enviar(_proveedor(ApiFalsa(estado, cuerpo)))
    assert error.value.causa == causa
    assert error.value.reintentable is reintentable
    assert "texto en inglés" not in error.value.mensaje  # nunca el mensaje crudo del proveedor
    assert f"error {estado}" in error.value.mensaje


def test_el_error_404_nombra_el_modelo_configurado() -> None:
    with pytest.raises(ErrorLLM) as error:
        _enviar(_proveedor(ApiFalsa(404, _error("not_found_error"))))
    assert "«claude-haiku-5-5»" in error.value.mensaje
    assert "LLM_MODELO" in error.value.mensaje


@pytest.mark.parametrize(
    ("falla", "causa"),
    [(httpx2.ConnectError("sin red"), "red"), (httpx2.ReadTimeout("lento"), "tiempo")],
)
def test_sin_conexion_o_sin_respuesta(falla: Exception, causa: str) -> None:
    def manejador(peticion: httpx2.Request) -> httpx2.Response:
        raise falla

    with pytest.raises(ErrorLLM) as error:
        _enviar(_proveedor(manejador))
    assert error.value.causa == causa
    assert error.value.reintentable


# --- Creación desde la configuración -------------------------------------------------
def test_sin_clave_avisa_sin_pedirla_en_el_chat() -> None:
    config = Configuracion(_env_file=None, anthropic_api_key=None)
    with pytest.raises(ErrorLLM) as error:
        ProveedorAnthropic.desde_configuracion(config)
    assert error.value.causa == "credenciales"
    assert ".env" in error.value.mensaje
    assert "no la pegue en el chat" in error.value.mensaje


def test_con_clave_toma_modelo_y_esfuerzo_de_la_configuracion() -> None:
    config = Configuracion(
        _env_file=None,
        anthropic_api_key="clave-de-prueba",
        llm_modelo="claude-sonnet-5-5",
        llm_esfuerzo="high",
    )
    proveedor = ProveedorAnthropic.desde_configuracion(config)  # no hace ninguna llamada
    assert proveedor.modelo == "claude-sonnet-5-5"
    assert proveedor.esfuerzo == "high"
