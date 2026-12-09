"""La API HTTP del agente, con FastAPI (Pasos 16 y 17).

Rutas:
    GET  /                              la página del chat (web/index.html, Paso 17)
    GET  /web/...                       sus archivos: estilos, JavaScript, ícono
    POST /api/chat                      un mensaje de la analista → el turno del agente
    POST /api/confirmations/{id}        el botón Aprobar o Rechazar de una tarjeta
    GET  /api/sessions/{id}             lo que vio la analista en esa conversación (D96)
    GET  /api/reportes/alertas          descarga el reporte de alertas en Markdown
    GET  /api/health                    ¿está vivo el servidor? ¿hay modelo?
    GET  /docs                          la documentación interactiva que arma FastAPI
    POST /mcp                           servidor MCP, sin las que cambian el maestro (Paso 21)

Cómo se usa:
    uv run uvicorn registro_contratos.api.app:app --reload

Decisiones (D91 a D99):
- Sin clave del modelo el servidor arranca igual (D97): el chat y los botones responden
  503 con un mensaje claro, y el reporte de alertas y /api/health funcionan.
- Quién confirma lo pone el SERVIDOR (API_USUARIO), nunca el navegador ni el modelo (D98).
- Cada conversación trabaja en su carpeta out/sesiones/<id>/ (D95): dos analistas no se
  pisan la copia del maestro.
- Todo error sale en español como {"error": "..."} (D99); un error inesperado, sin detalles
  técnicos (esos quedan en la consola del servidor).
- Encabezados de seguridad en cada respuesta (D102), ver ENCABEZADOS_SEGURIDAD.
- La fecha de "hoy" de las conversaciones: API_HOY o, si está vacía, la del servidor (D104).
- Topes de la demo abierta (Paso 19, D116 a D119, api/limites.py): por día, por conversación
  y por visitante; al pasarse, 429 en español con Retry-After.
- El costo de cada turno queda en out/costos.jsonl (D120), con origen "web".
- /docs y /openapi.json se apagan con API_DOCS=false (D123).

Por qué las rutas son `def` y no `async def`: el agente llama al modelo y escribe archivos
de forma bloqueante. FastAPI ejecuta las rutas `def` en hilos aparte, así un turno largo no
detiene a los demás pedidos.
"""

import logging
import mimetypes
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import ExitStack, asynccontextmanager, contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi import Path as RutaParam  # "Path" ya es la ruta de archivos (pathlib)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from starlette.exceptions import HTTPException

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.ciclo import Agente, Topes
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.costos import costo_aproximado
from registro_contratos.agente.llm.proveedor_anthropic import ProveedorAnthropic
from registro_contratos.agente.llm.tipos import ErrorLLM
from registro_contratos.agente.registro_costos import ARCHIVO_COSTOS, RegistroCostos, leer_costos
from registro_contratos.agente.sesion import Sesion, nuevo_id_sesion
from registro_contratos.api.esquemas import (
    MAXIMO_CARACTERES_ID,
    EntradaConversacion,
    EstadoSesion,
    PedidoChat,
    PedidoConfirmacion,
    RespuestaTurno,
    Salud,
    UsoApi,
    respuesta_de_turno,
    tarjetas,
)
from registro_contratos.api.limites import ORIGEN_WEB, Limites, TopeAlcanzado, TopesDemo
from registro_contratos.api.sesiones import (
    AlmacenSesiones,
    Conversacion,
    SesionNoEncontrada,
    SesionOcupada,
    SinCupo,
)
from registro_contratos.config import RAIZ_PROYECTO, Configuracion
from registro_contratos.dominio.alertas import calcular_alertas, generar_reporte
from registro_contratos.dominio.lectura import leer_maestro
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.dominio.validacion import describir_detalles
from registro_contratos.herramientas.contexto import CARPETA_SALIDA, Contexto
from registro_contratos.herramientas.contratos import maestro_vigente
from registro_contratos.herramientas.errores import ErrorHerramienta
from registro_contratos.reutilizable.servidor_mcp import crear_servidor_mcp

registro_log = logging.getLogger(__name__)

CARPETA_SESIONES = "sesiones"  # out/sesiones/<id>/ (D95)
CARPETA_MCP_WEB = "mcp-web"  # out/mcp-web/: lo que deja /mcp en línea (D136)
RUTA_MCP = "/mcp"
# Los sitios desde los que Claude conecta un conector personalizado (D139).
ORIGENES_MCP = ("https://claude.ai", "https://claude.com")
CARPETA_WEB = RAIZ_PROYECTO / "web"  # la página del chat (Paso 17)

# Windows a veces anota .js como "text/plain" en su registro, y Python toma ese tipo. Con
# `nosniff` (D102) el navegador se negaría a ejecutar app.js. Se fija el tipo correcto.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")

# --- Encabezados de seguridad (D102) ---------------------------------------------------
# CSP ("política de seguridad del contenido"): de dónde puede cargar cosas la página.
# - default-src 'none': nada, salvo lo que se permite abajo;
# - script-src / style-src 'self': solo los archivos de este servidor. Sin 'unsafe-inline',
#   un <script> o un onclick="…" metido en la página no se ejecuta;
# - connect-src 'self': el JavaScript solo puede hablar con esta misma API;
# - frame-ancestors 'none': ninguna otra página puede meter esta dentro de un marco (así no
#   pueden engañar a la analista para que pulse Aprobar sin saberlo).
CSP_PAGINA = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# /docs (Swagger) carga sus scripts y estilos de un CDN y trae un script en línea: recibe
# una política más abierta, SOLO esa ruta. Si se apaga en producción se decide en el Paso 19.
CSP_DOCS = (
    "default-src 'none'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)
RUTAS_DOCS = ("/docs", "/openapi.json")
ENCABEZADOS_SEGURIDAD = {
    "X-Content-Type-Options": "nosniff",  # el navegador no "adivina" el tipo de un archivo
    "X-Frame-Options": "DENY",  # lo mismo que frame-ancestors, para navegadores viejos
    "Referrer-Policy": "no-referrer",  # al salir de la página no se cuenta de dónde venía
}

# --- Mensajes de error (D99) -----------------------------------------------------------
MENSAJE_SIN_CLAVE = (
    "Falta configurar la clave del modelo en el servidor (ANTHROPIC_API_KEY en el archivo "
    ".env). Mientras tanto, el reporte de alertas sí funciona."
)
MENSAJE_SIN_CUPO = (
    "El servidor ya tiene el máximo de {maximo} conversaciones abiertas. Intente de nuevo "
    "en unos minutos."
)
MENSAJE_SESION_NO_ENCONTRADA = (
    # D140: puede ser por inactividad o porque el servidor se reinició; la página pregunta
    # el id de arranque (/api/health) y le dice a la analista cuál de las dos fue.
    "Esa conversación ya no existe: venció por inactividad o el servidor se reinició. "
    "Empiece una conversación nueva."
)
MENSAJE_SESION_OCUPADA = (
    "Esta conversación todavía está atendiendo el mensaje anterior. Espere la respuesta y "
    "vuelva a intentarlo."
)
MENSAJE_CONFIRMACION_NO_PENDIENTE = (
    "La confirmación «{id}» no está pendiente en esta conversación: ya se resolvió, se "
    "canceló o no existe."
)
MENSAJE_DATOS_NO_VALIDOS = "Hay datos no válidos en el pedido."
MENSAJE_RUTA_NO_EXISTE = "Esa dirección no existe en la API."
MENSAJE_METODO_NO_PERMITIDO = "Esa dirección no acepta ese método."
MENSAJE_ERROR_INESPERADO = (
    "Ocurrió un error inesperado en el servidor. Intente de nuevo; si se repite, avise al "
    "equipo técnico."
)
MENSAJE_REPORTE_FALLO = "No se pudo generar el reporte de alertas: {error}"

# Texto de las acciones de la analista en la transcripción (D96).
TEXTO_APROBO = "Aprobó {id}: {tarjeta}"
TEXTO_RECHAZO = "Rechazó {id}: {tarjeta}"


VISITANTE_DESCONOCIDO = "desconocido"  # si el servidor no sabe la IP (no debería pasar)


class ErrorApi(HTTPException):
    """Un error que se le explica a quien llamó: código HTTP y mensaje en español.
    `headers`: encabezados extra, por ejemplo Retry-After en un 429."""

    def __init__(self, codigo: int, mensaje: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(status_code=codigo, detail=mensaje, headers=headers)


def error_de_tope(tope: TopeAlcanzado) -> ErrorApi:
    """El 429 de un tope (D117): con Retry-After si se libera solo."""
    encabezados = {"Retry-After": str(tope.segundos)} if tope.segundos is not None else None
    return ErrorApi(429, tope.mensaje, encabezados)


def visitante_de(solicitud: Request) -> str:
    """La IP del visitante, solo para contar sus mensajes en memoria (D119). Detrás de un
    proxy (Render), uvicorn la toma de X-Forwarded-For con --proxy-headers (Paso 20)."""
    return solicitud.client.host if solicitud.client is not None else VISITANTE_DESCONOCIDO


def crear_app(
    *,
    config: Configuracion | None = None,
    adaptador: AdaptadorLLM | None = None,
    instrucciones: Instrucciones | None = None,
    raiz: Path = RAIZ_PROYECTO,
    hoy: Callable[[], date] | None = None,
    reloj_sesiones: Callable[[], float] = time.monotonic,
    carpeta_sesiones: Path | None = None,
    carpeta_web: Path = CARPETA_WEB,
    demo: bool = False,
    ruta_costos: Path | None = None,
    reloj_limites: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FastAPI:
    """Arma la aplicación. Sin argumentos usa el .env, el modelo real y el proyecto.

    Las pruebas pasan un ModeloFalso (`adaptador`), una copia temporal del proyecto (`raiz`),
    una fecha fija (`hoy`) y relojes que pueden adelantar (`reloj_sesiones`, para el
    vencimiento, y `reloj_limites`, para el cambio de día de los topes).
    El servidor de demostración (scripts/servidor_demo.py, D106) usa `demo=True`, para que la
    página muestre la franja «modo demostración», y su propia `carpeta_sesiones` y
    `ruta_costos` (así no se mezcla con el gasto real)."""
    config = config or Configuracion()
    ruta_costos = ruta_costos or raiz / CARPETA_SALIDA / ARCHIVO_COSTOS
    if hoy is None:
        # D104: API_HOY fija la fecha; si está vacía, la del servidor al abrir cada sesión.
        fecha_fija = config.api_hoy
        hoy = (lambda: fecha_fija) if fecha_fija is not None else date.today
    instrucciones = instrucciones or cargar_instrucciones()
    if adaptador is None:
        try:
            adaptador = ProveedorAnthropic.desde_configuracion(config)
        except ErrorLLM:
            # D97: sin clave el servidor arranca igual; el chat responderá 503.
            registro_log.warning("Sin clave del modelo: el chat responderá 503.")
            adaptador = None
    agente = (
        Agente(
            adaptador=adaptador,
            instrucciones=instrucciones,
            topes=Topes.desde_configuracion(config),
            costos=RegistroCostos(ruta_costos, ORIGEN_WEB),
        )
        if adaptador is not None
        else None
    )
    # Los topes de la demo (D116); el gasto de hoy se recupera de costos.jsonl.
    limites = Limites(
        TopesDemo.desde_configuracion(config),
        gasto_previo=leer_costos(ruta_costos),
        reloj=reloj_limites,
    )
    modelo = adaptador.modelo if adaptador is not None else config.llm_modelo
    # "anthropic" es el proveedor configurado (aunque falte la clave); "otro" solo aparece en
    # las pruebas, que usan el modelo falso.
    es_anthropic = adaptador is None or isinstance(adaptador, ProveedorAnthropic)
    proveedor = "demostracion" if demo else ("anthropic" if es_anthropic else "otro")
    almacen = AlmacenSesiones(
        maximo=config.api_max_sesiones,
        minutos=config.api_minutos_sesion,
        reloj=reloj_sesiones,
    )
    carpeta_sesiones = carpeta_sesiones or raiz / CARPETA_SALIDA / CARPETA_SESIONES
    # D140: un id nuevo en cada arranque. Las conversaciones viven en memoria (D94): si este
    # id cambió, la página sabe que se perdieron por un reinicio y no por inactividad.
    id_instancia = secrets.token_hex(8)

    # D136 y D139: el servidor MCP en línea (las 5 herramientas que no tocan el maestro), en
    # /mcp. Cada llamada trabaja en out/mcp-web/ con la fecha de ese momento; no toca las
    # conversaciones.
    def contexto_mcp() -> Contexto:
        return Contexto(
            raiz=raiz,
            hoy=hoy(),
            sesion_id="mcp-web",
            carpeta_out=raiz / CARPETA_SALIDA / CARPETA_MCP_WEB,
            usuario=config.api_usuario,
        )

    servidor_mcp = (
        crear_servidor_mcp(contexto_mcp, en_linea=True) if config.api_mcp else None
    )

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        """Lo que se enciende al arrancar el servidor y se apaga al detenerlo: el
        administrador de pedidos de /mcp (el SDK lo exige para atenderlos)."""
        if servidor_mcp is None:
            yield
            return
        async with servidor_mcp.session_manager.run():
            yield

    app = FastAPI(
        lifespan=ciclo_de_vida,
        redoc_url=None,  # una sola documentación (/docs) basta
        # D123: con API_DOCS=false no hay /docs ni /openapi.json (404), la única página con
        # una CSP más abierta. En producción se apaga (Paso 20).
        docs_url="/docs" if config.api_docs else None,
        openapi_url="/openapi.json" if config.api_docs else None,
        title="Registro de Contratos Vigentes",
        description=(
            "API del agente que registra los contratos del buzón. Los textos van en español; "
            "las claves del JSON, en inglés."
        ),
        version="0.1.0",
        # FastAPI trae telemetría (OpenTelemetry) encendida: no envía nada si nadie configura
        # un destino, pero sí toma el cuerpo de cada pedido, que aquí lleva datos de
        # contratos. Se apaga para que nada salga del servidor sin decidirlo (los costos y
        # la trazabilidad van en out/log.jsonl; la observabilidad externa es del Paso 19).
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    _instalar_manejo_de_errores(app)
    _instalar_encabezados(app)

    # --- Ayudas internas (usan lo de arriba) ------------------------------------------
    def agente_disponible() -> Agente:
        if agente is None:
            raise ErrorApi(503, MENSAJE_SIN_CLAVE)
        return agente

    def nueva_sesion() -> Sesion:
        sesion_id = nuevo_id_sesion()
        return Sesion.nueva(
            hoy=hoy(),
            raiz=raiz,
            carpeta_out=carpeta_sesiones / sesion_id,
            usuario=config.api_usuario,  # D98: lo pone el servidor
            sesion_id=sesion_id,
        )

    def abrir(sesion_id: str) -> Conversacion:
        try:
            return almacen.obtener(sesion_id)
        except SesionNoEncontrada:
            raise ErrorApi(404, MENSAJE_SESION_NO_ENCONTRADA) from None

    def reservar(solicitud: Request, conversacion: Conversacion | None) -> None:
        """Revisa los topes de la demo para UN turno (D116); si se alcanzó uno, 429.
        Sin `conversacion`, el turno abre una nueva."""
        try:
            limites.reservar(
                visitante_de(solicitud),
                nueva=conversacion is None,
                mensajes_sesion=conversacion.mensajes if conversacion else 0,
                usd_sesion=(
                    costo_aproximado(modelo, conversacion.sesion.uso) or 0.0
                    if conversacion
                    else 0.0
                ),
            )
        except TopeAlcanzado as tope:
            raise error_de_tope(tope) from None
        if conversacion is not None:
            conversacion.mensajes += 1

    @contextmanager
    def turno_de(conversacion: Conversacion) -> Iterator[None]:
        """Reserva la conversación para UN turno; si ya hay otro en curso, 409 (D94)."""
        with ExitStack() as pila:
            try:
                pila.enter_context(almacen.turno(conversacion))
            except SesionOcupada:
                raise ErrorApi(409, MENSAJE_SESION_OCUPADA) from None
            yield

    # --- Rutas ------------------------------------------------------------------------
    @app.post("/api/chat", response_model=RespuestaTurno, tags=["chat"])
    def chat(pedido: PedidoChat, solicitud: Request) -> RespuestaTurno:
        """Un mensaje de la analista. Sin `session_id` se abre una conversación nueva.
        Un mensaje nuevo cancela las tarjetas abiertas (D80): escribir "sí" no aprueba.
        Antes del turno se revisan los topes de la demo (D116): si se alcanzó uno, 429."""
        el_agente = agente_disponible()
        if pedido.session_id is None:
            reservar(solicitud, None)  # una conversación nueva: se revisa antes de crearla
            try:
                conversacion = almacen.crear(nueva_sesion)
            except SinCupo:
                raise ErrorApi(
                    503, MENSAJE_SIN_CUPO.format(maximo=config.api_max_sesiones)
                ) from None
            conversacion.mensajes = 1
        else:
            conversacion = abrir(pedido.session_id)
        sesion = conversacion.sesion
        with turno_de(conversacion):
            if pedido.session_id is not None:
                reservar(solicitud, conversacion)
            conversacion.transcripcion.append(
                EntradaConversacion(role="analyst", action="message", text=pedido.message)
            )
            turno = el_agente.responder(sesion, pedido.message)
            costo = costo_aproximado(modelo, turno.uso)
            limites.sumar_gasto(costo)
            respuesta = respuesta_de_turno(sesion.id, turno, costo)
            conversacion.transcripcion.append(_entrada_del_agente(respuesta))
        return respuesta

    @app.post(
        "/api/confirmations/{confirmation_id}", response_model=RespuestaTurno, tags=["chat"]
    )
    def confirmar(
        confirmation_id: Annotated[str, RutaParam(min_length=1, max_length=20)],
        pedido: PedidoConfirmacion,
        solicitud: Request,
    ) -> RespuestaTurno:
        """El botón Aprobar (`approve: true`) o Rechazar (`approve: false`) de una tarjeta.
        Solo funciona con el `session_id` de la conversación donde nació la tarjeta.
        Un botón cuenta como un mensaje para los topes de la demo (D116)."""
        el_agente = agente_disponible()
        conversacion = abrir(pedido.session_id)
        sesion = conversacion.sesion
        with turno_de(conversacion):
            # Se revisa DENTRO del turno: si dos clics llegan juntos, el segundo ya no la ve.
            pendiente = next((p for p in sesion.pendientes if p.id == confirmation_id), None)
            if pendiente is None:
                raise ErrorApi(404, MENSAJE_CONFIRMACION_NO_PENDIENTE.format(id=confirmation_id))
            # Después de saber que la tarjeta existe: un clic repetido no gasta un mensaje.
            reservar(solicitud, conversacion)
            plantilla = TEXTO_APROBO if pedido.approve else TEXTO_RECHAZO
            conversacion.transcripcion.append(
                EntradaConversacion(
                    role="analyst",
                    action="approve" if pedido.approve else "reject",
                    confirmation_id=pendiente.id,
                    text=plantilla.format(id=pendiente.id, tarjeta=pendiente.tarjeta),
                )
            )
            turno = el_agente.resolver(sesion, confirmation_id, aprobar=pedido.approve)
            costo = costo_aproximado(modelo, turno.uso)
            limites.sumar_gasto(costo)
            respuesta = respuesta_de_turno(sesion.id, turno, costo)
            conversacion.transcripcion.append(_entrada_del_agente(respuesta))
        return respuesta

    @app.get("/api/sessions/{session_id}", response_model=EstadoSesion, tags=["chat"])
    def ver_sesion(
        session_id: Annotated[str, RutaParam(min_length=1, max_length=MAXIMO_CARACTERES_ID)],
    ) -> EstadoSesion:
        """Lo que vio la analista (D96): sus mensajes y botones, las respuestas con su tabla
        de herramientas y las tarjetas abiertas. No el historial interno del modelo."""
        conversacion = abrir(session_id)
        sesion = conversacion.sesion
        pendientes = tarjetas(sesion.pendientes)
        return EstadoSesion(
            session_id=sesion.id,
            user=sesion.usuario,
            today=sesion.hoy,
            transcript=list(conversacion.transcripcion),
            confirmations=pendientes,
            needs_confirmation=bool(pendientes),
            usage=UsoApi.desde(sesion.uso, costo_aproximado(modelo, sesion.uso)),
        )

    @app.get("/api/reportes/alertas", tags=["reportes"])
    def descargar_alertas(
        session_id: Annotated[
            str | None, Query(min_length=1, max_length=MAXIMO_CARACTERES_ID)
        ] = None,
    ) -> Response:
        """El reporte de alertas en Markdown, para descargar. No usa el modelo.

        Con `session_id`: el maestro de esa conversación (con lo que registró) y su fecha.
        Sin él: el maestro original de datos/ y la fecha de hoy del servidor. No escribe
        nada: solo calcula y devuelve el texto."""
        try:
            if session_id is not None:
                ctx = abrir(session_id).sesion.contexto
                maestro = maestro_vigente(ctx)
            else:
                ctx = Contexto(raiz=raiz, hoy=hoy())
                maestro = _maestro_original(raiz)
            texto = generar_reporte(calcular_alertas(maestro, ctx.hoy, ctx.reglas()))
        except ErrorHerramienta as error:
            registro_log.error("No se pudo generar el reporte de alertas: %s", error)
            raise ErrorApi(500, MENSAJE_REPORTE_FALLO.format(error=error)) from None
        return Response(
            content=texto,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="alertas-{ctx.hoy}.md"'},
        )

    @app.get("/api/health", response_model=Salud, tags=["servidor"])
    def salud() -> Salud:
        """¿Está vivo el servidor y hay modelo? Nunca muestra la clave."""
        return Salud(
            ok=True,
            provider=proveedor,
            model=modelo,
            llm_disponible=agente is not None,
            demo=demo,
            instance_id=id_instancia,
            session_minutes=config.api_minutos_sesion,
        )

    # --- La página del chat (Paso 17) ------------------------------------------------
    # Se sirve en "/" y sus archivos en "/web/…". No se monta la carpeta en "/" para que las
    # rutas de la API sigan respondiendo 405 (método no permitido) en vez de 404.
    @app.get("/", include_in_schema=False)
    def pagina() -> FileResponse:
        return FileResponse(carpeta_web / "index.html", media_type="text/html; charset=utf-8")

    app.mount("/web", StaticFiles(directory=carpeta_web), name="web")

    # --- El servidor MCP en línea (Paso 21, D136) -------------------------------------
    if servidor_mcp is not None:
        mcp_http = servidor_mcp.streamable_http_app(
            streamable_http_path=RUTA_MCP,
            # Sin estado: cada pedido se atiende solo, sin guardar conexiones en memoria.
            # Sirve porque en línea no hay confirmaciones (no hace falta preguntar nada).
            stateless_http=True,
            json_response=True,  # respuestas JSON simples, sin flujo de eventos
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=config.hosts_mcp,
                # Ninguna página web, salvo Claude (D139): si Claude conecta el "conector
                # personalizado" con la marca de origen de su sitio, se acepta. Una página
                # de cualquier otro sitio recibe 403.
                allowed_origins=list(ORIGENES_MCP),
            ),
        )
        # Se agrega la ruta tal cual (no se "monta" la aplicación en /): así las demás
        # rutas siguen respondiendo 404 y 405 como antes.
        app.router.routes.extend(mcp_http.routes)
    return app


def _instalar_encabezados(app: FastAPI) -> None:
    """Agrega los encabezados de seguridad (D102) a TODAS las respuestas: la página, sus
    archivos y la API. Las respuestas de la API, además, no se guardan en caché: llevan
    datos de contratos y no deben quedar copiados en el navegador ni en un proxy."""

    @app.middleware("http")
    async def _encabezados(
        pedido: Request, siguiente: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        respuesta = await siguiente(pedido)
        ruta = pedido.url.path
        respuesta.headers.update(ENCABEZADOS_SEGURIDAD)
        es_docs = ruta in RUTAS_DOCS or ruta.startswith("/docs/")
        respuesta.headers["Content-Security-Policy"] = CSP_DOCS if es_docs else CSP_PAGINA
        if ruta.startswith("/api/"):
            respuesta.headers["Cache-Control"] = "no-store"
        return respuesta


# --- Piezas sueltas ---------------------------------------------------------------------
def _entrada_del_agente(respuesta: RespuestaTurno) -> EntradaConversacion:
    """La respuesta del agente como línea de la transcripción."""
    return EntradaConversacion(
        role="agent",
        text=respuesta.reply,
        reason=respuesta.reason,
        tool_calls=list(respuesta.tool_calls),
        warnings=list(respuesta.warnings),
    )


def _maestro_original(raiz: Path) -> list[FilaMaestro]:
    """El maestro de datos/ (solo lectura). Con filas dañadas no se arma el reporte: un
    reporte al que le faltan contratos sería engañoso."""
    lectura = leer_maestro(raiz)
    if lectura.errores:
        detalle = "; ".join(f"{p.archivo}: {p.mensaje}" for p in lectura.errores)
        raise ErrorHerramienta(f"el maestro tiene errores ({detalle})")
    return lectura.datos


def _instalar_manejo_de_errores(app: FastAPI) -> None:
    """Todo error sale como {"error": "..."} en español (D99)."""

    @app.exception_handler(HTTPException)
    def _http(_: Request, error: HTTPException) -> JSONResponse:
        mensaje = str(error.detail)
        if error.status_code == 404 and mensaje == "Not Found":
            mensaje = MENSAJE_RUTA_NO_EXISTE
        elif error.status_code == 405:
            mensaje = MENSAJE_METODO_NO_PERMITIDO
        # Los encabezados del error (por ejemplo Retry-After en un 429) se conservan.
        return JSONResponse(
            {"error": mensaje}, status_code=error.status_code, headers=error.headers
        )

    @app.exception_handler(RequestValidationError)
    def _validacion(_: Request, error: RequestValidationError) -> JSONResponse:
        # Una frase por campo, por ejemplo "message: tiene 4100 caracteres y el máximo es 4000".
        return JSONResponse(
            {"error": MENSAJE_DATOS_NO_VALIDOS, "details": describir_detalles(error.errors())},
            status_code=422,
        )

    @app.exception_handler(Exception)
    def _inesperado(_: Request, error: Exception) -> JSONResponse:
        # El detalle técnico va a la consola del servidor, nunca a quien llamó.
        registro_log.exception("Error inesperado en la API", exc_info=error)
        return JSONResponse({"error": MENSAJE_ERROR_INESPERADO}, status_code=500)


app = crear_app()
