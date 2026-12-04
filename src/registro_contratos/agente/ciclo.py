"""El ciclo del agente: el "motor" de cada turno de la conversación (Paso 13).

Un turno empieza cuando la analista escribe y termina cuando el modelo responde con texto
(o cuando se llega a un tope). En medio, el ciclo repite:

    1. le envía al modelo: prompt + historial + herramientas;
    2. si el modelo pide herramientas, las ejecuta una por una, en el orden pedido (D75),
       y le devuelve TODOS los resultados juntos en un solo mensaje;
    3. vuelve a 1, hasta que el modelo responde con texto.

Lo que el ciclo garantiza:
- Topes (D69): como máximo N llamadas al modelo por turno y M tokens por sesión. Si se
  llega a uno, el mensaje lo arma el código, no el modelo.
- Ningún error cierra la sesión (D72): el error de una herramienta vuelve al modelo como
  resultado con error; el de un modelo termina el turno con un mensaje en español.
- Una herramienta que requiere confirmación NO se ejecuta (D71): queda pendiente hasta el
  botón Aprobar (Paso 14). Así ningún "sí" escrito puede confirmar un campo.
- Cada pedido de herramienta del historial tiene su resultado, aunque no se haya ejecutado:
  si no, la siguiente llamada a la API sería rechazada.
- Cada llamada al modelo deja una línea en el log, sin el contenido de la conversación (D73).

El ciclo no sabe de contratos: la lógica de negocio vive en las herramientas.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from registro_contratos.agente.instrucciones import Instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM, definiciones_de
from registro_contratos.agente.llm.tipos import (
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    Respuesta,
    ResultadoHerramienta,
    Uso,
)
from registro_contratos.agente.sesion import Sesion
from registro_contratos.config import Configuracion
from registro_contratos.herramientas.base import REGISTRO, Registro, Resultado
from registro_contratos.observabilidad import (
    registrar_llamada,
    registrar_llamada_modelo,
    ultimo_resumen,
)

# Cómo terminó un turno.
MotivoTurno = Literal[
    "respondio",  # el modelo terminó y respondió con texto
    "tope_iteraciones",  # se llegó al máximo de llamadas al modelo en el turno
    "tope_tokens_sesion",  # la sesión ya gastó su máximo de tokens
    "error_modelo",  # el modelo no respondió (clave, red, sobrecarga…)
    "rechazo",  # el modelo se negó a responder
    "respuesta_cortada",  # la respuesta pasó el máximo de tokens y se cortó
    "contexto_lleno",  # la conversación ya no cabe en el modelo
]

# Qué pasó con una herramienta pedida por el modelo.
EstadoLlamada = Literal["ok", "error", "pendiente", "no_ejecutada"]

# --- Mensajes que arma el código (no el modelo) --------------------------------------
MENSAJE_TOPE_ITERACIONES = (
    "Llegué al límite de {tope} pasos en este turno y me detuve para no gastar de más. "
    "Alcancé a hacer {llamadas} llamadas a herramientas (las ve en la tabla). "
    "Escríbame «continúa» para seguir."
)
MENSAJE_TOPE_TOKENS = (
    "Esta conversación llegó a su límite de uso ({tope} tokens). Para seguir, empiece una "
    "conversación nueva: lo que ya quedó registrado se conserva."
)
MENSAJE_RECHAZO = (
    "El modelo no pudo responder a esta solicitud. Reformúlela, o pida algo relacionado con "
    "el registro de contratos."
)
MENSAJE_CORTADA = (
    "La respuesta fue más larga de lo permitido y se cortó. Pídame algo más acotado, por "
    "ejemplo un mensaje del buzón a la vez."
)
MENSAJE_CONTEXTO_LLENO = (
    "La conversación ya es demasiado larga para el modelo. Empiece una conversación nueva: "
    "lo que ya quedó registrado se conserva."
)
# Lo que recibe el modelo cuando pide una herramienta que requiere aprobación (D71).
MENSAJE_PENDIENTE = (
    "No se ejecutó: esta acción necesita que la analista la apruebe con el botón Aprobar. "
    "Dígale qué se va a escribir y espere su aprobación; no la dé por hecha."
)
MENSAJE_NO_EJECUTADA = "No se ejecutó: la respuesta del modelo se cortó antes de terminar."
RESUMEN_PENDIENTE = "pendiente de aprobación"


@dataclass(frozen=True)
class Topes:
    """Los topes del ciclo (D69). Los valores por defecto son los del plan (CA1)."""

    iteraciones: int = 25
    tokens_sesion: int = 400_000

    @classmethod
    def desde_configuracion(cls, config: Configuracion) -> "Topes":
        return cls(
            iteraciones=config.llm_tope_iteraciones, tokens_sesion=config.llm_tope_tokens_sesion
        )


@dataclass(frozen=True)
class LlamadaRealizada:
    """Una herramienta que pidió el modelo en el turno, para mostrarla en la tabla.
    `resumen` es la frase segura del log (D74): sin valores del contrato ni nombres."""

    herramienta: str
    argumentos: Mapping[str, object]
    estado: EstadoLlamada
    resumen: str


@dataclass(frozen=True)
class Turno:
    """El resultado de un turno: lo que se le muestra a la analista."""

    texto: str
    motivo: MotivoTurno
    llamadas: list[LlamadaRealizada] = field(default_factory=list)
    uso: Uso = field(default_factory=Uso)  # tokens de ESTE turno

    @property
    def pendientes(self) -> list[LlamadaRealizada]:
        """Las acciones que esperan la aprobación de la analista (Paso 14)."""
        return [llamada for llamada in self.llamadas if llamada.estado == "pendiente"]


class Agente:
    def __init__(
        self,
        *,
        adaptador: AdaptadorLLM,
        instrucciones: Instrucciones,
        registro: Registro = REGISTRO,
        topes: Topes | None = None,
    ) -> None:
        self._adaptador = adaptador
        self._instrucciones = instrucciones
        self._registro = registro
        self._topes = topes or Topes()
        # Las definiciones se arman una vez: siempre iguales, para la caché (D59).
        self._definiciones = definiciones_de(registro)

    def responder(self, sesion: Sesion, texto: str) -> Turno:
        """Atiende un mensaje de la analista y devuelve el turno completo."""
        sesion.agregar_del_usuario(Mensaje.del_usuario(texto))
        llamadas: list[LlamadaRealizada] = []
        uso_turno = Uso()

        for _ in range(self._topes.iteraciones):
            if sesion.uso.total >= self._topes.tokens_sesion:
                mensaje = MENSAJE_TOPE_TOKENS.format(tope=self._topes.tokens_sesion)
                return Turno(mensaje, "tope_tokens_sesion", llamadas, uso_turno)
            try:
                respuesta = self._adaptador.enviar(
                    sistema=self._instrucciones.texto,
                    mensajes=sesion.mensajes_para_enviar(),
                    herramientas=self._definiciones,
                )
            except ErrorLLM as error:
                # La sesión sigue viva: el próximo mensaje de la analista vuelve a intentar.
                return Turno(error.mensaje, "error_modelo", llamadas, uso_turno)

            sesion.sumar_uso(respuesta.uso)
            uso_turno = uso_turno.mas(respuesta.uso)
            self._registrar_en_log(sesion, respuesta)
            if respuesta.bloques:  # la API no acepta un mensaje del asistente vacío
                sesion.agregar_respuesta(respuesta.como_mensaje())

            match respuesta.motivo_fin:
                case "herramientas" if respuesta.llamadas:
                    resultados = [
                        self._ejecutar(llamada, sesion, llamadas) for llamada in respuesta.llamadas
                    ]
                    sesion.agregar_del_usuario(Mensaje.con_resultados(resultados))
                case "pausa":
                    pass  # el proveedor pausó el turno: se continúa reenviando
                case "tope_tokens":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    texto_final = _unir(respuesta.texto, MENSAJE_CORTADA)
                    return Turno(texto_final, "respuesta_cortada", llamadas, uso_turno)
                case "rechazo":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    return Turno(MENSAJE_RECHAZO, "rechazo", llamadas, uso_turno)
                case "contexto_lleno":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    return Turno(MENSAJE_CONTEXTO_LLENO, "contexto_lleno", llamadas, uso_turno)
                case _:  # "fin" (o "herramientas" sin ninguna pedida): el modelo respondió
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    return Turno(respuesta.texto, "respondio", llamadas, uso_turno)

        mensaje = MENSAJE_TOPE_ITERACIONES.format(
            tope=self._topes.iteraciones, llamadas=len(llamadas)
        )
        return Turno(mensaje, "tope_iteraciones", llamadas, uso_turno)

    # --- Herramientas ------------------------------------------------------------------
    def _ejecutar(
        self,
        llamada: LlamadaHerramienta,
        sesion: Sesion,
        llamadas: list[LlamadaRealizada],
    ) -> ResultadoHerramienta:
        """Ejecuta UNA herramienta pedida por el modelo y anota la llamada para la tabla.
        Nunca lanza excepciones: el registro ya convierte cualquier error en un Resultado."""
        ctx = sesion.contexto
        herramienta = self._registro.obtener(llamada.nombre)
        if herramienta is not None and herramienta.requiere_confirmacion:
            # D71: no se ejecuta. Se deja en el log, igual que las demás llamadas (CA4).
            mensaje_id = llamada.argumentos.get("mensaje_id")
            registrar_llamada(
                ctx.ruta_log,
                herramienta=llamada.nombre,
                sesion_id=ctx.sesion_id,
                mensaje_id=mensaje_id if isinstance(mensaje_id, str) else None,
                ok=False,
                resumen=RESUMEN_PENDIENTE,
                nombres_sensibles=ctx.nombres_sensibles,
            )
            llamadas.append(
                LlamadaRealizada(llamada.nombre, llamada.argumentos, "pendiente", RESUMEN_PENDIENTE)
            )
            contenido = Resultado[object](ok=False, error=MENSAJE_PENDIENTE).model_dump_json()
            return ResultadoHerramienta(llamada_id=llamada.id, contenido=contenido)

        resultado = self._registro.ejecutar(llamada.nombre, llamada.argumentos, ctx)
        resumen = ultimo_resumen(ctx.ruta_log, llamada.nombre) or resultado.error or "ok"
        estado: EstadoLlamada = "ok" if resultado.ok else "error"
        llamadas.append(LlamadaRealizada(llamada.nombre, llamada.argumentos, estado, resumen))
        return ResultadoHerramienta(
            llamada_id=llamada.id,
            # El Resultado completo en JSON: {"ok": true, "data": …} o {"ok": false, "error": …}.
            # Sin el campo vacío (data o error), para no gastar tokens en nada.
            contenido=resultado.model_dump_json(exclude_none=True),
            es_error=not resultado.ok,
        )

    def _cerrar_sin_ejecutar(
        self, respuesta: Respuesta, sesion: Sesion, llamadas: list[LlamadaRealizada]
    ) -> None:
        """Si una respuesta que NO se va a atender trae pedidos de herramientas (por ejemplo,
        se cortó a mitad), cada uno recibe un resultado "no ejecutado". Así el historial
        sigue siendo válido para la siguiente llamada a la API."""
        if not respuesta.llamadas:
            return
        resultados = []
        for llamada in respuesta.llamadas:
            llamadas.append(
                LlamadaRealizada(llamada.nombre, llamada.argumentos, "no_ejecutada", "no ejecutada")
            )
            resultados.append(
                ResultadoHerramienta(
                    llamada_id=llamada.id, contenido=MENSAJE_NO_EJECUTADA, es_error=True
                )
            )
        sesion.agregar_del_usuario(Mensaje.con_resultados(resultados))

    def _registrar_en_log(self, sesion: Sesion, respuesta: Respuesta) -> None:
        """Una línea por llamada al modelo (D73): solo números, nunca la conversación."""
        registrar_llamada_modelo(
            sesion.contexto.ruta_log,
            sesion_id=sesion.id,
            modelo=respuesta.modelo,
            instrucciones=self._instrucciones.version,
            motivo_fin=respuesta.motivo_fin,
            entrada=respuesta.uso.entrada,
            salida=respuesta.uso.salida,
            cache_leida=respuesta.uso.cache_leida,
            cache_escrita=respuesta.uso.cache_escrita,
        )


def _unir(*partes: str) -> str:
    """Une los textos que no estén vacíos, separados por una línea en blanco."""
    return "\n\n".join(parte.strip() for parte in partes if parte.strip())


def nombres_de(llamadas: Sequence[LlamadaRealizada]) -> list[str]:
    """Los nombres de las herramientas llamadas, en orden (para las pruebas y el resumen)."""
    return [llamada.herramienta for llamada in llamadas]
