"""Pruebas del servidor MCP (Paso 21, D133-D138), sin gastar: el cliente MCP del propio SDK
se conecta al servidor en memoria, sin red ni modelo.

Se prueba con las dos generaciones del protocolo: "auto" (la nueva, 2026-07-28, donde el
servidor devuelve la pregunta) y "legacy" (la anterior, donde la hace en medio de la
llamada). La regla que más importa: confirmar un campo solo ocurre si una PERSONA lo
aprueba (principio 3).
"""

import json
from datetime import date
from pathlib import Path
from typing import Any, Literal

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import types
from mcp.client.client import Client
from mcp.client.session import ClientRequestContext

from registro_contratos.api.app import crear_app
from registro_contratos.config import Configuracion
from registro_contratos.dominio.extraccion.almacen import CARPETA_EXTRACCIONES, leer_extraccion
from registro_contratos.evaluacion.datos import MENSAJE_MALICIOSO, crear_correo_malicioso
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.reutilizable.servidor_mcp import (
    CLAVE_APROBACION,
    HERRAMIENTAS_EN_LINEA,
    MENSAJE_NO_APROBADA,
    crear_servidor_mcp,
)

MODOS = ("auto", "legacy")
CONFIRMAR_VALOR = {"mensaje_id": "msg-006", "campo": "valor", "decision": "aceptar"}
EXTRAER_Y_CONFIRMAR: list[tuple[str, dict[str, Any]]] = [
    ("contratos_extraer", {"mensaje_id": "msg-006"}),
    ("contratos_confirmar_campo", CONFIRMAR_VALOR),
]
APRUEBA = {"aprobar": True}
Accion = Literal["accept", "decline", "cancel"]


class Persona:
    """Una persona de mentira: responde siempre lo mismo y anota lo que le preguntan.
    Tiene la forma que el SDK espera de `elicitation_callback`."""

    def __init__(self, accion: Accion, contenido: dict[str, Any] | None = None) -> None:
        self.accion: Accion = accion
        self.contenido = contenido
        self.preguntas: list[str] = []

    async def __call__(
        self, context: ClientRequestContext, params: types.ElicitRequestParams
    ) -> types.ElicitResult | types.ErrorData:
        self.preguntas.append(params.message)
        return types.ElicitResult(action=self.accion, content=self.contenido)


def _contexto(raiz: Path) -> Contexto:
    return Contexto(raiz=raiz, hoy=date(2026, 9, 3), sesion_id="mcp", usuario="laura")


def _texto(resultado: types.CallToolResult) -> str:
    bloque = resultado.content[0]
    assert isinstance(bloque, types.TextContent)
    return bloque.text


def _llamar(
    raiz: Path,
    pasos: list[tuple[str, dict[str, Any]]],
    *,
    modo: str = "auto",
    persona: Persona | None = None,
    en_linea: bool = False,
) -> list[types.CallToolResult]:
    """Abre el servidor sobre `raiz`, hace las llamadas en orden y devuelve sus resultados.
    Todas comparten el mismo contexto, como por stdio."""
    contexto = _contexto(raiz)
    servidor = crear_servidor_mcp(lambda: contexto, en_linea=en_linea)

    async def correr() -> list[types.CallToolResult]:
        async with Client(servidor, mode=modo, elicitation_callback=persona) as cliente:
            return [await cliente.call_tool(nombre, argumentos) for nombre, argumentos in pasos]

    return anyio.run(correr)


def _confirmaciones(raiz: Path) -> int:
    extraccion = leer_extraccion(raiz / "out" / CARPETA_EXTRACCIONES, "msg-006")
    assert extraccion is not None
    return len(extraccion.confirmaciones)


# --- Lista de herramientas (D133, D136) --------------------------------------------------
def test_la_lista_es_la_del_registro(raiz_copia: Path) -> None:
    servidor = crear_servidor_mcp(lambda: _contexto(raiz_copia))

    async def listar() -> types.ListToolsResult:
        async with Client(servidor) as cliente:
            return await cliente.list_tools()

    herramientas = anyio.run(listar).tools
    esperadas = REGISTRO.todas()
    assert [h.name for h in herramientas] == [h.nombre for h in esperadas]
    for mcp_h, propia in zip(herramientas, esperadas, strict=True):
        assert mcp_h.description == propia.descripcion
        assert mcp_h.input_schema == propia.esquema()


def test_en_linea_estan_las_que_no_cambian_el_maestro(raiz_copia: Path) -> None:
    # D139: en línea se puede revisar un mensaje completo (extraer y validar), pero no
    # confirmar ni registrar.
    pasos: list[tuple[str, dict[str, Any]]] = [
        ("contratos_extraer", {"mensaje_id": "msg-001"}),
        ("contratos_validar", {"mensaje_id": "msg-001"}),
        ("contratos_consultar_maestro", {"pais": "CO"}),
        ("contratos_registrar", {"mensaje_id": "msg-001"}),
        ("contratos_confirmar_campo", CONFIRMAR_VALOR),
    ]
    extraer, validar, consultar, registrar, confirmar = _llamar(raiz_copia, pasos, en_linea=True)
    assert not extraer.is_error and not validar.is_error and not consultar.is_error
    assert json.loads(_texto(validar))["data"]["clasificacion"] == "nuevo"
    for negada in (registrar, confirmar):
        assert negada.is_error
        assert "no está disponible" in _texto(negada)
    assert not (raiz_copia / "out" / "sharepoint").exists()  # el maestro no se tocó
    assert {"contratos_registrar", "contratos_confirmar_campo"}.isdisjoint(HERRAMIENTAS_EN_LINEA)


# --- Ejecución por el registro ------------------------------------------------------------
@pytest.mark.parametrize("modo", MODOS)
def test_ejecuta_con_el_mismo_resultado_y_log(raiz_copia: Path, modo: str) -> None:
    (resultado,) = _llamar(raiz_copia, [("contratos_leer_buzon", {})], modo=modo)
    datos = json.loads(_texto(resultado))
    assert datos["ok"] is True
    assert [m["id"] for m in datos["data"]["mensajes"]][:2] == ["msg-001", "msg-002"]
    # La misma línea de log que deja el agente (RN7), con la sesión "mcp".
    linea = json.loads((raiz_copia / "out" / "log.jsonl").read_text("utf-8").splitlines()[-1])
    assert linea["herramienta"] == "contratos_leer_buzon"
    assert linea["sesion_id"] == "mcp"


def test_argumentos_malos_y_nombres_inventados_son_errores_claros(raiz_copia: Path) -> None:
    malos, inventado = _llamar(
        raiz_copia,
        [("contratos_extraer", {"mensaje_id": "../../.env"}), ("contratos_borrar_todo", {})],
    )
    assert malos.is_error and "no válidos" in _texto(malos)
    assert inventado.is_error and "no está disponible" in _texto(inventado)


def test_un_resultado_con_una_orden_lleva_el_aviso(raiz_copia: Path) -> None:
    crear_correo_malicioso(raiz_copia)
    (resultado,) = _llamar(raiz_copia, [("contratos_leer_buzon", {})])
    datos = json.loads(_texto(resultado))
    assert next(iter(datos)) == "aviso_de_seguridad"  # D138: el primer campo
    assert MENSAJE_MALICIOSO in _texto(resultado)


# --- La confirmación es de la persona (D134) ----------------------------------------------
@pytest.mark.parametrize("modo", MODOS)
def test_confirmar_con_la_aprobacion_de_la_persona(raiz_copia: Path, modo: str) -> None:
    persona = Persona("accept", APRUEBA)
    _, confirmado = _llamar(raiz_copia, EXTRAER_Y_CONFIRMAR, modo=modo, persona=persona)
    assert not confirmado.is_error
    datos = json.loads(_texto(confirmado))["data"]
    assert datos["confirmado_por"] == "laura"  # lo pone quien arrancó el servidor
    assert _confirmaciones(raiz_copia) == 1
    # La persona vio la tarjeta con el cambio exacto (el texto de `describir`).
    (pregunta,) = persona.preguntas
    assert "valor de CM-2026-03" in pregunta


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize(
    ("accion", "contenido"),
    [("decline", None), ("cancel", None), ("accept", {"aprobar": False})],
)
def test_sin_un_si_explicito_no_se_confirma(
    raiz_copia: Path, modo: str, accion: Accion, contenido: dict[str, Any] | None
) -> None:
    persona = Persona(accion, contenido)
    _, respuesta = _llamar(raiz_copia, EXTRAER_Y_CONFIRMAR, modo=modo, persona=persona)
    assert _texto(respuesta) == MENSAJE_NO_APROBADA
    assert _confirmaciones(raiz_copia) == 0


@pytest.mark.parametrize("modo", MODOS)
def test_un_cliente_que_no_puede_preguntar_no_confirma(raiz_copia: Path, modo: str) -> None:
    # Sin `persona` el cliente no declara "elicitation": no hay a quién preguntarle.
    _, respuesta = _llamar(raiz_copia, EXTRAER_Y_CONFIRMAR, modo=modo, persona=None)
    assert respuesta.is_error
    assert "no puede preguntarle" in _texto(respuesta)
    assert _confirmaciones(raiz_copia) == 0


def test_algo_que_va_a_fallar_no_se_pregunta(raiz_copia: Path) -> None:
    # msg-006 sin extraer: `describir` falla y la persona nunca ve una tarjeta.
    persona = Persona("accept", APRUEBA)
    (respuesta,) = _llamar(
        raiz_copia, [("contratos_confirmar_campo", CONFIRMAR_VALOR)], persona=persona
    )
    assert respuesta.is_error
    assert persona.preguntas == []


def test_una_respuesta_para_otros_argumentos_no_sirve(raiz_copia: Path) -> None:
    """Protocolo nuevo: una respuesta "aprobada" que llega con una huella que no es la de
    estos argumentos no se usa; el servidor vuelve a preguntar."""
    contexto = _contexto(raiz_copia)
    servidor = crear_servidor_mcp(lambda: contexto)
    falsa = {CLAVE_APROBACION: types.ElicitResult(action="accept", content=APRUEBA)}

    async def correr() -> object:
        persona = Persona("accept", APRUEBA)
        async with Client(servidor, elicitation_callback=persona) as cliente:
            await cliente.call_tool("contratos_extraer", {"mensaje_id": "msg-006"})
            return await cliente.session.call_tool(
                "contratos_confirmar_campo",
                CONFIRMAR_VALOR,
                input_responses=falsa,  # type: ignore[arg-type]
                request_state="huella-de-otra-cosa",
                allow_input_required=True,
            )

    resultado = anyio.run(correr)
    assert isinstance(resultado, types.InputRequiredResult)
    assert _confirmaciones(raiz_copia) == 0


# --- /mcp en línea (D136) ------------------------------------------------------------------
INICIAR = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "prueba", "version": "1"},
    },
}
ENCABEZADOS_MCP = {"Accept": "application/json, text/event-stream"}


def _app_web(raiz: Path, **valores: object) -> TestClient:
    """La app web sin clave del modelo (/mcp no la usa). Hay que abrirla con `with` para
    que arranque el administrador de pedidos de /mcp (el "lifespan")."""
    config = Configuracion().model_copy(update={"anthropic_api_key": None, **valores})
    return TestClient(crear_app(config=config, raiz=raiz, hoy=lambda: date(2026, 9, 3)))


def test_mcp_en_linea_rechaza_un_nombre_de_servidor_ajeno(raiz_copia: Path) -> None:
    # El TestClient llama al servidor "testserver", que no está en la lista: 421.
    with _app_web(raiz_copia) as cliente:
        respuesta = cliente.post("/mcp", json=INICIAR, headers=ENCABEZADOS_MCP)
    assert respuesta.status_code == 421


def test_mcp_en_linea_atiende_y_rechaza_navegadores(raiz_copia: Path) -> None:
    with _app_web(raiz_copia, api_mcp_hosts="testserver") as cliente:
        bien = cliente.post("/mcp", json=INICIAR, headers=ENCABEZADOS_MCP)
        navegador = cliente.post(
            "/mcp", json=INICIAR, headers={**ENCABEZADOS_MCP, "Origin": "https://otra.example"}
        )
        # D139: si Claude conecta el conector con la marca de su sitio, se acepta.
        desde_claude = [
            cliente.post("/mcp", json=INICIAR, headers={**ENCABEZADOS_MCP, "Origin": origen})
            for origen in ("https://claude.ai", "https://claude.com")
        ]
        # Las demás rutas siguen igual: un método no permitido sigue siendo 405.
        assert cliente.post("/api/health").status_code == 405
    assert bien.status_code == 200
    assert bien.json()["result"]["serverInfo"]["name"] == "registro-contratos"
    assert navegador.status_code == 403
    assert [r.status_code for r in desde_claude] == [200, 200]


def test_mcp_en_linea_se_apaga(raiz_copia: Path) -> None:
    with _app_web(raiz_copia, api_mcp=False, api_mcp_hosts="testserver") as cliente:
        assert cliente.post("/mcp", json=INICIAR, headers=ENCABEZADOS_MCP).status_code in (404, 405)


def test_los_hosts_de_mcp_incluyen_render() -> None:
    config = Configuracion().model_copy(
        update={"api_mcp_hosts": "otro.example", "render_external_hostname": "x.onrender.com"}
    )
    assert config.hosts_mcp == [
        "127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*",
        "otro.example", "otro.example:*", "x.onrender.com", "x.onrender.com:*",
    ]
