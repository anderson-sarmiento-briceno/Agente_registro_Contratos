"""La forma de lo que entra y sale de la API (Paso 16).

Las claves del JSON van en inglés, como en el plan (D91): es lo habitual en una API y lo
que espera quien la use desde otro programa. El código y los textos siguen en español.

Por qué Pydantic: FastAPI valida cada pedido contra estos modelos ANTES de llamar a la
ruta. Un pedido mal armado (sin mensaje, con 10.000 caracteres, con "approve": "sí")
recibe un 422 con el campo y la razón en español, y el agente ni se entera.
"""

from collections.abc import Sequence
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from registro_contratos.agente.ciclo import LlamadaRealizada, Turno
from registro_contratos.agente.llm.tipos import Uso
from registro_contratos.agente.sesion import ConfirmacionPendiente

# El mensaje más largo que acepta el chat (D99). Alcanza de sobra para lo que escribe una
# persona, y evita que alguien envíe un documento entero (que además costaría tokens).
MAXIMO_CARACTERES_MENSAJE = 4000
# Un id de sesión es de 32 caracteres (D98); se deja margen, pero no texto sin límite.
MAXIMO_CARACTERES_ID = 64

IdSesion = Annotated[str, Field(min_length=1, max_length=MAXIMO_CARACTERES_ID)]


class _Entrada(BaseModel):
    """Base de los pedidos: un campo que no existe se rechaza (por ejemplo "user": quién
    confirma lo pone el servidor, nunca el navegador, D98)."""

    model_config = ConfigDict(extra="forbid")


class _Salida(BaseModel):
    model_config = ConfigDict(frozen=True)


# --- Lo que entra -------------------------------------------------------------------
class PedidoChat(_Entrada):
    """POST /api/chat. Sin session_id se abre una conversación nueva."""

    session_id: IdSesion | None = None
    message: Annotated[str, Field(min_length=1, max_length=MAXIMO_CARACTERES_MENSAJE)]

    @field_validator("message")
    @classmethod
    def _no_vacio(cls, valor: str) -> str:
        """Un mensaje de puros espacios no dice nada: se rechaza en vez de gastar tokens."""
        if not valor.strip():
            raise ValueError("el mensaje no puede estar vacío")
        return valor.strip()


class PedidoConfirmacion(_Entrada):
    """POST /api/confirmations/{id}: el botón Aprobar (true) o Rechazar (false).

    StrictBool: solo true o false. "sí", "1" o "yes" se rechazan, para que nada se apruebe
    por una conversión automática."""

    session_id: IdSesion
    approve: StrictBool


# --- Lo que sale --------------------------------------------------------------------
class UsoApi(_Salida):
    """Tokens gastados. `cost_usd` es aproximado (None si no se conoce la tarifa)."""

    input: int
    output: int
    cache_read: int
    cache_write: int
    total: int
    cost_usd: float | None = None

    @classmethod
    def desde(cls, uso: Uso, costo: float | None) -> "UsoApi":
        return cls(
            input=uso.entrada,
            output=uso.salida,
            cache_read=uso.cache_leida,
            cache_write=uso.cache_escrita,
            total=uso.total,
            cost_usd=round(costo, 6) if costo is not None else None,
        )


class LlamadaApi(_Salida):
    """Una fila de la tabla de herramientas: qué se llamó, en qué orden y cómo terminó."""

    tool: str
    arguments: dict[str, object]
    # ok · error · pendiente · rechazada · cancelada · no_ejecutada (los del ciclo)
    status: str
    summary: str  # la frase segura del log (D74)
    suspicious: bool = False  # el resultado traía texto que parece una orden (D87)

    @classmethod
    def desde(cls, llamada: LlamadaRealizada) -> "LlamadaApi":
        return cls(
            tool=llamada.herramienta,
            arguments=dict(llamada.argumentos),
            status=llamada.estado,
            summary=llamada.resumen,
            suspicious=llamada.parece_orden,
        )


class TarjetaApi(_Salida):
    """Una confirmación abierta: lo que el front muestra con los botones (D92)."""

    id: str
    tool: str
    card: str  # "Se escribirá «2027-08-31» en fecha_fin de CM-2026-03 (msg-006); …"

    @classmethod
    def desde(cls, pendiente: ConfirmacionPendiente) -> "TarjetaApi":
        return cls(id=pendiente.id, tool=pendiente.herramienta, card=pendiente.tarjeta)


def tarjetas(pendientes: Sequence[ConfirmacionPendiente]) -> list[TarjetaApi]:
    return [TarjetaApi.desde(p) for p in pendientes]


class RespuestaTurno(_Salida):
    """Lo que devuelven POST /api/chat y POST /api/confirmations/{id}."""

    session_id: str
    reply: str  # ya revisada por el guardarraíl de valores (D84)
    reason: str  # cómo terminó el turno: respondio, esperando_aprobacion, tope_iteraciones…
    tool_calls: list[LlamadaApi]  # en el orden en que se llamaron
    # Todas las tarjetas abiertas (D92): pueden ser varias, como las 4 de msg-006.
    confirmations: list[TarjetaApi]
    needs_confirmation: bool
    warnings: list[str]  # avisos de los guardarraíles, por ejemplo "⚠ Se ocultaron…"
    usage: UsoApi  # de ESTE turno


def respuesta_de_turno(sesion_id: str, turno: Turno, costo: float | None) -> RespuestaTurno:
    pendientes = tarjetas(turno.pendientes)
    return RespuestaTurno(
        session_id=sesion_id,
        reply=turno.texto,
        reason=turno.motivo,
        tool_calls=[LlamadaApi.desde(llamada) for llamada in turno.llamadas],
        confirmations=pendientes,
        needs_confirmation=bool(pendientes),
        warnings=list(turno.avisos),
        usage=UsoApi.desde(turno.uso, costo),
    )


class EntradaConversacion(_Salida):
    """Una línea de lo que vio la analista (D96): lo que ella hizo o lo que respondió el
    agente. NO es el historial interno del modelo (ese lleva resultados en JSON, avisos del
    sistema y razonamiento, y no se muestra)."""

    role: Literal["analyst", "agent"]
    # Para la analista: escribió un mensaje (message) o pulsó un botón (approve, reject).
    action: Literal["message", "approve", "reject"] | None = None
    confirmation_id: str | None = None
    text: str
    reason: str | None = None  # solo del agente
    tool_calls: list[LlamadaApi] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EstadoSesion(_Salida):
    """GET /api/sessions/{id}: para que el front pueda volver a pintar la conversación."""

    session_id: str
    user: str
    today: date
    transcript: list[EntradaConversacion]
    confirmations: list[TarjetaApi]
    needs_confirmation: bool
    usage: UsoApi  # de toda la conversación


class Salud(_Salida):
    """GET /api/health. Nunca lleva la clave ni parte de ella."""

    ok: bool
    provider: str
    model: str
    llm_disponible: bool
    # True en el servidor de demostración (D106): la página muestra «modo demostración».
    demo: bool = False
    # Cambia cada vez que el servidor arranca (D140). La página lo guarda al empezar una
    # conversación; si luego recibe "esa conversación no existe", lo compara con el actual
    # para decir la causa real: el servidor se reinició, o la conversación venció.
    instance_id: str = ""
    # Minutos sin uso tras los que una conversación vence (API_MINUTOS_SESION).
    session_minutes: int = 0
