"""El adaptador real: habla con Claude a través del SDK oficial `anthropic`.

Hace cuatro cosas, y ninguna más (la lógica de negocio vive en las herramientas):
1. traduce nuestros tipos (tipos.py) al formato de la API, y la respuesta de vuelta;
2. pide la caché automática del prefijo repetido (D59) y aplica el esfuerzo (D58);
3. deja los reintentos al SDK (D60): 2 reintentos solo cuando vale la pena (429, 5xx, red);
4. convierte cada error del SDK en un ErrorLLM con un mensaje en español (D61).

La clave se lee de la configuración (.env) como SecretStr y solo se usa para crear el
cliente: nunca se imprime ni se guarda en el log.
"""

from collections.abc import Sequence
from typing import cast

import anthropic
from anthropic.types import (
    AssistantMessageParam,
    ContentBlockParam,
    Message,
    MessageParam,
    OutputConfigParam,
    StopReason,
    SystemMessageParam,
    TextBlock,
    ToolParam,
    ToolUseBlock,
    UserMessageParam,
)

from registro_contratos.agente.llm.tipos import (
    Bloque,
    BloqueOpaco,
    DefinicionHerramienta,
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    MotivoFin,
    Respuesta,
    ResultadoHerramienta,
    Texto,
    Uso,
)
from registro_contratos.config import Configuracion, Esfuerzo

PROVEEDOR = "anthropic"

# Espacio máximo de una respuesta, en tokens. Alcanza de sobra para pedir herramientas o
# escribir el resumen del lote, y sigue siendo seguro sin streaming.
MAX_TOKENS = 16_000
# Reintentos del SDK (D60). No hay bucle propio: así no se gastan llamadas de más.
REINTENTOS = 2
# Espera máxima por intento, en segundos. Con los reintentos, el peor caso es 3 por 120 s.
ESPERA_SEGUNDOS = 120.0

# Cómo se dice en nuestras palabras el motivo de fin de la API.
_MOTIVOS: dict[StopReason, MotivoFin] = {
    "end_turn": "fin",
    "stop_sequence": "fin",
    "tool_use": "herramientas",
    "max_tokens": "tope_tokens",
    "refusal": "rechazo",
    "pause_turn": "pausa",
    "model_context_window_exceeded": "contexto_lleno",
}


class ProveedorAnthropic:
    """Cumple AdaptadorLLM usando Claude."""

    def __init__(
        self, *, cliente: anthropic.Anthropic, modelo: str, esfuerzo: Esfuerzo | None = None
    ) -> None:
        # El cliente se recibe ya creado: en producción lo crea desde_configuracion; en
        # las pruebas se le pasa uno con un transporte falso (sin red y sin gastar).
        self._cliente = cliente
        self._modelo = modelo
        self._esfuerzo = esfuerzo

    @classmethod
    def desde_configuracion(cls, config: Configuracion) -> "ProveedorAnthropic":
        """Crea el adaptador con la clave, el modelo y el esfuerzo del .env.
        Sin clave no se puede hablar con el modelo: se avisa con claridad y sin rodeos."""
        if config.anthropic_api_key is None:
            raise ErrorLLM(
                "Falta la clave del modelo. Escríbala en el archivo .env como "
                "ANTHROPIC_API_KEY=… (no la pegue en el chat). Sin clave, la demo "
                "(scripts/demo.py) sigue funcionando.",
                reintentable=False,
                causa="credenciales",
            )
        cliente = anthropic.Anthropic(
            api_key=config.anthropic_api_key.get_secret_value(),
            max_retries=REINTENTOS,
            timeout=ESPERA_SEGUNDOS,
        )
        return cls(cliente=cliente, modelo=config.llm_modelo, esfuerzo=config.llm_esfuerzo)

    @property
    def modelo(self) -> str:
        return self._modelo

    @property
    def esfuerzo(self) -> Esfuerzo | None:
        return self._esfuerzo

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        try:
            respuesta = self._cliente.messages.create(
                model=self._modelo,
                max_tokens=MAX_TOKENS,
                system=sistema if sistema else anthropic.omit,
                messages=mensajes_para_api(mensajes),
                tools=herramientas_para_api(herramientas) if herramientas else anthropic.omit,
                # Caché automática (D59): la API guarda el prefijo más largo que se repite
                # (herramientas → prompt → conversación) y en la siguiente llamada lo cobra
                # mucho más barato. Si el prefijo es corto, simplemente no se guarda.
                cache_control={"type": "ephemeral"},
                output_config=self._config_salida(),
                # Sin `thinking`: claude-haiku-5-5 razona solo, de forma adaptativa.
            )
        except anthropic.APIError as error:
            raise traducir_error(error, modelo=self._modelo) from error
        return respuesta_desde_api(respuesta)

    def _config_salida(self) -> OutputConfigParam | anthropic.Omit:
        """El esfuerzo solo se envía si está configurado; si no, decide el proveedor."""
        if self._esfuerzo is None:
            return anthropic.omit
        return {"effort": self._esfuerzo}


# --- De nuestros tipos a la API ----------------------------------------------------
def herramientas_para_api(herramientas: Sequence[DefinicionHerramienta]) -> list[ToolParam]:
    """Cada herramienta en el formato de la API, en el MISMO orden (importa para la caché)."""
    return [
        {"name": h.nombre, "description": h.descripcion, "input_schema": h.esquema}
        for h in herramientas
    ]


def mensajes_para_api(mensajes: Sequence[Mensaje]) -> list[MessageParam]:
    """La conversación en el formato de la API. Los roles cambian de nombre
    (usuario → user, asistente → assistant, sistema → system) y cada bloque se traduce."""
    return [_mensaje_para_api(mensaje) for mensaje in mensajes]


def _mensaje_para_api(mensaje: Mensaje) -> MessageParam:
    if mensaje.rol == "sistema":
        # Un mensaje del operador a mitad de la conversación (D70): solo lleva texto.
        sistema: SystemMessageParam = {
            "role": "system",
            "content": "\n".join(b.texto for b in mensaje.bloques if isinstance(b, Texto)),
        }
        return sistema
    traducidos = (_bloque_para_api(bloque) for bloque in mensaje.bloques)
    contenido = [bloque for bloque in traducidos if bloque is not None]
    if mensaje.rol == "usuario":
        usuario: UserMessageParam = {"role": "user", "content": contenido}
        return usuario
    asistente: AssistantMessageParam = {"role": "assistant", "content": contenido}
    return asistente


def _bloque_para_api(bloque: Bloque) -> ContentBlockParam | None:
    match bloque:
        case Texto():
            return {"type": "text", "text": bloque.texto}
        case LlamadaHerramienta():
            return {
                "type": "tool_use",
                "id": bloque.id,
                "name": bloque.nombre,
                "input": bloque.argumentos,
            }
        case ResultadoHerramienta():
            return {
                "type": "tool_result",
                "tool_use_id": bloque.llamada_id,
                "content": bloque.contenido,
                "is_error": bloque.es_error,
            }
        case BloqueOpaco():
            if bloque.proveedor != PROVEEDOR:
                return None  # un bloque de otro proveedor no le sirve a este: se omite
            # Se devuelve EXACTAMENTE como llegó (D57). cast: los datos vienen de la propia
            # API (respuesta_desde_api), así que ya tienen la forma de un bloque válido.
            return cast(ContentBlockParam, bloque.datos)


# --- De la API a nuestros tipos ----------------------------------------------------
def respuesta_desde_api(mensaje: Message) -> Respuesta:
    """La respuesta de la API en nuestros tipos. Texto y llamadas se traducen; todo lo
    demás (el razonamiento interno, por ejemplo) se guarda como BloqueOpaco, sin tocarlo."""
    bloques: list[Bloque] = []
    for bloque in mensaje.content:
        if isinstance(bloque, TextBlock):
            bloques.append(Texto(texto=bloque.text))
        elif isinstance(bloque, ToolUseBlock):
            bloques.append(
                LlamadaHerramienta(id=bloque.id, nombre=bloque.name, argumentos=bloque.input)
            )
        else:
            # mode="json" y sin valores nulos: queda listo para reenviarlo tal cual.
            datos = bloque.model_dump(mode="json", exclude_none=True)
            bloques.append(BloqueOpaco(proveedor=PROVEEDOR, datos=datos))
    uso = mensaje.usage
    return Respuesta(
        bloques=bloques,
        motivo_fin=_MOTIVOS.get(mensaje.stop_reason, "fin") if mensaje.stop_reason else "fin",
        uso=Uso(
            entrada=uso.input_tokens,
            salida=uso.output_tokens,
            cache_leida=uso.cache_read_input_tokens or 0,
            cache_escrita=uso.cache_creation_input_tokens or 0,
        ),
        modelo=mensaje.model,
        # El SDK solo lo llena cuando la respuesta viene de la red; si falta, queda None.
        id_solicitud=getattr(mensaje, "_request_id", None),
    )


# --- Errores ---------------------------------------------------------------------------
def traducir_error(error: anthropic.APIError, *, modelo: str) -> ErrorLLM:
    """Convierte un error del SDK en un ErrorLLM en español (D61).

    Se decide por la CLASE del error (y su código estable), nunca leyendo el texto del
    mensaje, que puede cambiar. El orden importa: primero las clases más específicas
    (por ejemplo, OverloadedError es un caso particular de InternalServerError).
    Cuando el error llega aquí, el SDK ya hizo sus reintentos."""
    match error:
        case anthropic.AuthenticationError():
            return ErrorLLM(
                "La clave del modelo no es válida o fue revocada (error 401). Revise "
                "ANTHROPIC_API_KEY en el archivo .env.",
                reintentable=False,
                causa="credenciales",
            )
        case anthropic.PaymentRequiredError():
            return ErrorLLM(
                "La cuenta del modelo tiene un problema de facturación (error 402). Revise "
                "el saldo o el medio de pago en la consola de Anthropic.",
                reintentable=False,
                causa="facturacion",
            )
        case anthropic.PermissionDeniedError():
            return ErrorLLM(
                "La clave no tiene permiso para esta operación (error 403). Revise los "
                "permisos de la cuenta en la consola de Anthropic.",
                reintentable=False,
                causa="permiso",
            )
        case anthropic.NotFoundError():
            return ErrorLLM(
                f"El modelo «{modelo}» no existe o la cuenta no tiene acceso a él (error 404). "
                "Revise LLM_MODELO en el archivo .env.",
                reintentable=False,
                causa="modelo",
            )
        case anthropic.RateLimitError() if error.error_code == "enforced_spend_limit_reached":
            return ErrorLLM(
                "La cuenta llegó a su tope de gasto mensual (error 429). Hay que subir el "
                "tope en la consola de Anthropic o esperar al próximo periodo.",
                reintentable=False,
                causa="tope_gasto",
            )
        case anthropic.RateLimitError():
            return ErrorLLM(
                "Se hicieron demasiadas peticiones al modelo en poco tiempo (error 429). "
                "Espere un minuto e intente de nuevo.",
                reintentable=True,
                causa="limite",
            )
        case anthropic.ContentTooLargeError():
            return ErrorLLM(
                "La conversación es demasiado grande para enviarla al modelo (error 413). "
                "Empiece una conversación nueva.",
                reintentable=False,
                causa="tamano",
            )
        case anthropic.BadRequestError():
            return ErrorLLM(
                "El modelo rechazó la petición por un formato no válido (error 400). "
                "Avise al equipo técnico.",
                reintentable=False,
                causa="peticion",
            )
        case anthropic.OverloadedError():
            return ErrorLLM(
                "El servicio del modelo está sobrecargado en este momento (error 529). "
                "Intente de nuevo en unos minutos.",
                reintentable=True,
                causa="sobrecarga",
            )
        case anthropic.InternalServerError():
            return ErrorLLM(
                f"El servicio del modelo tuvo una falla interna (error {error.status_code}). "
                "Intente de nuevo en unos minutos.",
                reintentable=True,
                causa="proveedor",
            )
        case anthropic.APIStatusError():
            return ErrorLLM(
                f"El servicio del modelo respondió con un error inesperado "
                f"(error {error.status_code}). Avise al equipo técnico.",
                reintentable=False,
                causa="proveedor",
            )
        case anthropic.APITimeoutError():
            return ErrorLLM(
                "El modelo tardó demasiado en responder. Intente de nuevo.",
                reintentable=True,
                causa="tiempo",
            )
        case anthropic.APIConnectionError():
            return ErrorLLM(
                "No hay conexión con el servicio del modelo. Revise la conexión a internet "
                "e intente de nuevo.",
                reintentable=True,
                causa="red",
            )
        case _:
            return ErrorLLM(
                "La respuesta del modelo llegó con un formato inesperado. Avise al equipo "
                "técnico.",
                reintentable=False,
                causa="proveedor",
            )
