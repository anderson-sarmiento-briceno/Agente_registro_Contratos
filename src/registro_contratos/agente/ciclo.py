"""El ciclo del agente: el "motor" de cada turno de la conversación (Pasos 13 y 14).

Un turno empieza cuando la analista escribe (responder) o resuelve una tarjeta con Aprobar
o Rechazar (resolver), y termina cuando el modelo responde con texto, cuando se llega a un
tope, o cuando todavía quedan tarjetas por resolver. En medio, el ciclo repite:

    1. le envía al modelo: prompt + historial + herramientas (+ avisos del sistema);
    2. si el modelo pide herramientas, las atiende una por una, en el orden pedido (D75),
       y le devuelve TODOS los resultados juntos en un solo mensaje;
    3. vuelve a 1, hasta que el modelo responde con texto.

Lo que el ciclo garantiza:
- Topes (D69): como máximo N llamadas al modelo por turno y M tokens por sesión. Si se
  llega a uno, el mensaje lo arma el código, no el modelo.
- Ningún error cierra la sesión (D72): el error de una herramienta vuelve al modelo como
  resultado con error; el de un modelo termina el turno con un mensaje en español.
- La confirmación humana la controla el servidor (CA3, Paso 14):
    * una herramienta con `requiere_confirmacion` NO se ejecuta al pedirla: se valida y se
      crea una TARJETA pendiente con sus argumentos fijos (D76);
    * solo `resolver(..., aprobar=True)` la ejecuta, y la herramienta misma verifica que la
      aprobación sea para ella y para esos argumentos (D77). Un "sí" escrito no aprueba;
    * lo que decidió la analista le llega al modelo en un aviso del sistema (D78), y el
      modelo se llama UNA vez, cuando ya no quedan tarjetas abiertas (D79);
    * un mensaje nuevo de la analista cancela las tarjetas abiertas (D80).
- Cada pedido de herramienta del historial tiene su resultado, aunque no se haya ejecutado:
  si no, la siguiente llamada a la API sería rechazada.
- Cada llamada al modelo deja una línea en el log, sin el contenido de la conversación (D73).
- Guardarraíles (Paso 15, guardarrailes.py): un resultado con texto externo que parece
  una orden le llega al modelo con un `aviso_de_seguridad` (D87), y la respuesta final se
  muestra sin los correos, números largos ni números de contrato que no salieron de la
  sesión (D84 a D86).

El ciclo no sabe de contratos: la lógica de negocio vive en las herramientas.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from registro_contratos.agente.guardarrailes import (
    buscar_ordenes,
    marcar_resultado,
    revisar_respuesta,
)
from registro_contratos.agente.instrucciones import Instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM, definiciones_de
from registro_contratos.agente.llm.tipos import (
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    Respuesta,
    ResultadoHerramienta,
    Texto,
    Uso,
)
from registro_contratos.agente.registro_costos import RegistroCostos, mensajes_procesados
from registro_contratos.agente.sesion import ConfirmacionPendiente, Sesion
from registro_contratos.config import Configuracion
from registro_contratos.herramientas.base import REGISTRO, Herramienta, Registro, Resultado
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.observabilidad import (
    registrar_guardarrail,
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
    "esperando_aprobacion",  # se resolvió una tarjeta, pero quedan otras abiertas
    "confirmacion_no_encontrada",  # esa tarjeta no existe o ya se resolvió
]

# Qué pasó con una herramienta pedida por el modelo.
EstadoLlamada = Literal[
    "ok",  # se ejecutó y salió bien
    "error",  # se ejecutó (o se intentó) y falló
    "pendiente",  # espera Aprobar o Rechazar (hay una tarjeta abierta)
    "rechazada",  # la analista pulsó Rechazar: no se ejecutó
    "cancelada",  # la analista escribió un mensaje nuevo sin resolverla: no se ejecutó
    "no_ejecutada",  # la respuesta del modelo se cortó o se rechazó antes de atenderla
]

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
MENSAJE_NO_EJECUTADA = "No se ejecutó: la respuesta del modelo se cortó antes de terminar."
# Para la analista, al resolver una tarjeta cuando todavía quedan otras (D79).
MENSAJE_ESPERANDO_UNA = "Listo. Queda 1 confirmación por resolver; cuando la resuelva, sigo."
MENSAJE_ESPERANDO = (
    "Listo. Quedan {cuantas} confirmaciones por resolver; cuando las resuelva todas, sigo."
)
# Lo que se agrega del lado de la analista cuando resolvió la última tarjeta con los
# botones. Por qué: la API exige que un mensaje de sistema vaya DESPUÉS de un mensaje del
# usuario, y aquí lo anterior es la respuesta del modelo (sin esto, la API responde 400).
# Solo describe lo que pasó en la pantalla; las decisiones van en el aviso del sistema.
MENSAJE_RESOLVIO_TARJETAS = (
    "[Acción en pantalla: la analista resolvió las tarjetas de confirmación con los botones.]"
)
MENSAJE_NO_ENCONTRADA = (
    "La confirmación «{id}» ya no está pendiente: se resolvió o se canceló antes."
)

# Lo que recibe el modelo como resultado al pedir una herramienta que requiere aprobación.
MENSAJE_PENDIENTE = (
    "Pendiente de aprobación ({id}): {tarjeta} No se ejecutó todavía: la analista la "
    "aprueba o la rechaza con un botón, y su decisión le llegará en un aviso del sistema. "
    "No la dé por hecha."
)
# Avisos del sistema para el modelo (D78): los escribe el código, nunca la analista.
AVISO_APROBADA = (
    "La analista aprobó {id} con el botón Aprobar y se ejecutó {herramienta}. "
    "Resultado: {resultado}"
)
AVISO_RECHAZADA = (
    "La analista rechazó {id} con el botón Rechazar; no se ejecutó: {tarjeta} "
    "Pregúntele qué quiere hacer con ese campo."
)
AVISO_CANCELADAS = (
    "La analista escribió un mensaje nuevo sin resolver estas confirmaciones; se cancelaron "
    "y no se ejecutaron: {lista} Si todavía hacen falta, pídalas de nuevo."
)

# Frases del log y de la tabla (sin valores del contrato: la tarjeta NO va al log).
RESUMEN_PENDIENTE = "pendiente de aprobación ({id})"
RESUMEN_RECHAZADA = "rechazada por la analista ({id})"
RESUMEN_CANCELADA = "cancelada por un mensaje nuevo ({id})"


@dataclass(frozen=True)
class Topes:
    """Los topes del ciclo (D69). Los valores por defecto son los de config.py: el de tokens
    subió de 400.000 a 1.000.000 en el Paso 19 (D122); el gasto lo controlan los topes en
    dólares de la API."""

    iteraciones: int = 25
    tokens_sesion: int = 1_000_000

    @classmethod
    def desde_configuracion(cls, config: Configuracion) -> "Topes":
        return cls(
            iteraciones=config.llm_tope_iteraciones, tokens_sesion=config.llm_tope_tokens_sesion
        )


@dataclass(frozen=True)
class LlamadaRealizada:
    """Una herramienta del turno, para mostrarla en la tabla.
    `resumen` es la frase segura del log (D74): sin valores del contrato ni nombres."""

    herramienta: str
    argumentos: Mapping[str, object]
    estado: EstadoLlamada
    resumen: str
    # True si el resultado traía texto externo que parece una orden (D87): la tabla lo
    # marca con ⚠ y el modelo recibió el aviso de seguridad.
    parece_orden: bool = False


@dataclass(frozen=True)
class Turno:
    """El resultado de un turno: lo que se le muestra a la analista."""

    texto: str  # ya revisado por el guardarraíl de valores (D84)
    motivo: MotivoTurno
    llamadas: list[LlamadaRealizada] = field(default_factory=list)
    uso: Uso = field(default_factory=Uso)  # tokens de ESTE turno
    # Las tarjetas abiertas al terminar el turno: lo que el front muestra con los botones
    # Aprobar y Rechazar (y el chat de la terminal, como preguntas).
    pendientes: tuple[ConfirmacionPendiente, ...] = ()
    # Notas de los guardarraíles para la analista, por ejemplo "⚠ Se ocultaron datos…".
    avisos: tuple[str, ...] = ()


class Agente:
    def __init__(
        self,
        *,
        adaptador: AdaptadorLLM,
        instrucciones: Instrucciones,
        registro: Registro = REGISTRO,
        topes: Topes | None = None,
        costos: RegistroCostos | None = None,
    ) -> None:
        self._adaptador = adaptador
        self._instrucciones = instrucciones
        self._registro = registro
        self._topes = topes or Topes()
        # Dónde se anota el costo de cada turno (D120); None = no se anota (evaluaciones,
        # pruebas).
        self._costos = costos
        # Las definiciones se arman una vez: siempre iguales, para la caché (D59).
        self._definiciones = definiciones_de(registro)

    # --- Las dos entradas: un mensaje escrito o un botón ---------------------------------
    def responder(self, sesion: Sesion, texto: str) -> Turno:
        """Atiende un mensaje de la analista y devuelve el turno completo.
        Si había tarjetas abiertas, se cancelan antes (D80): un texto nunca las aprueba."""
        llamadas: list[LlamadaRealizada] = []
        self._cancelar_pendientes(sesion, llamadas)
        sesion.agregar_del_usuario(Mensaje.del_usuario(texto))
        return self._continuar(sesion, llamadas)

    def resolver(self, sesion: Sesion, confirmacion_id: str, *, aprobar: bool) -> Turno:
        """La analista pulsó Aprobar (aprobar=True) o Rechazar en una tarjeta.

        Aprobar ejecuta la acción guardada, con sus argumentos fijos; Rechazar la descarta.
        Si todavía quedan tarjetas abiertas, el modelo NO se llama (D79): espera a que la
        analista las resuelva todas y entonces recibe todas las decisiones juntas."""
        pendiente = sesion.tomar_pendiente(confirmacion_id)
        if pendiente is None:
            texto = MENSAJE_NO_ENCONTRADA.format(id=confirmacion_id)
            return self._turno(sesion, texto, "confirmacion_no_encontrada", [], Uso())

        llamadas: list[LlamadaRealizada] = []
        if aprobar:
            self._ejecutar_aprobada(pendiente, sesion, llamadas)
        else:
            self._rechazar(pendiente, sesion, llamadas)

        if sesion.pendientes:
            cuantas = len(sesion.pendientes)
            texto = (
                MENSAJE_ESPERANDO_UNA if cuantas == 1 else MENSAJE_ESPERANDO.format(cuantas=cuantas)
            )
            return self._turno(sesion, texto, "esperando_aprobacion", llamadas, Uso())
        # Ya no quedan tarjetas: el modelo recibe las decisiones y sigue (D78, D79).
        sesion.agregar_del_usuario(Mensaje.del_usuario(MENSAJE_RESOLVIO_TARJETAS))
        return self._continuar(sesion, llamadas)

    # --- El bucle ----------------------------------------------------------------------
    def _continuar(self, sesion: Sesion, llamadas: list[LlamadaRealizada]) -> Turno:
        """Pregunta al modelo y atiende lo que pida, hasta que responda o llegue a un tope."""
        uso_turno = Uso()
        for _ in range(self._topes.iteraciones):
            if sesion.uso.total >= self._topes.tokens_sesion:
                mensaje = MENSAJE_TOPE_TOKENS.format(tope=self._topes.tokens_sesion)
                return self._turno(sesion, mensaje, "tope_tokens_sesion", llamadas, uso_turno)
            try:
                respuesta = self._adaptador.enviar(
                    sistema=self._instrucciones.texto,
                    mensajes=sesion.mensajes_para_enviar(),
                    herramientas=self._definiciones,
                )
            except ErrorLLM as error:
                # La sesión sigue viva: el próximo mensaje de la analista vuelve a intentar.
                return self._turno(sesion, error.mensaje, "error_modelo", llamadas, uso_turno)

            sesion.sumar_uso(respuesta.uso)
            uso_turno = uso_turno.mas(respuesta.uso)
            self._registrar_en_log(sesion, respuesta)
            if respuesta.bloques:  # la API no acepta un mensaje del asistente vacío
                sesion.agregar_respuesta(respuesta.como_mensaje())

            match respuesta.motivo_fin:
                case "herramientas" if respuesta.llamadas:
                    resultados = [
                        self._atender(llamada, sesion, llamadas) for llamada in respuesta.llamadas
                    ]
                    sesion.agregar_del_usuario(Mensaje.con_resultados(resultados))
                case "pausa":
                    pass  # el proveedor pausó el turno: se continúa reenviando
                case "tope_tokens":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    texto, avisos = self._revisar(sesion, respuesta.texto)
                    return self._turno(
                        sesion,
                        _unir(texto, MENSAJE_CORTADA),
                        "respuesta_cortada",
                        llamadas,
                        uso_turno,
                        avisos,
                    )
                case "rechazo":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    return self._turno(sesion, MENSAJE_RECHAZO, "rechazo", llamadas, uso_turno)
                case "contexto_lleno":
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    return self._turno(
                        sesion, MENSAJE_CONTEXTO_LLENO, "contexto_lleno", llamadas, uso_turno
                    )
                case _:  # "fin" (o "herramientas" sin ninguna pedida): el modelo respondió
                    self._cerrar_sin_ejecutar(respuesta, sesion, llamadas)
                    texto, avisos = self._revisar(sesion, respuesta.texto)
                    return self._turno(
                        sesion, texto, "respondio", llamadas, uso_turno, avisos
                    )

        mensaje = MENSAJE_TOPE_ITERACIONES.format(
            tope=self._topes.iteraciones, llamadas=len(llamadas)
        )
        return self._turno(sesion, mensaje, "tope_iteraciones", llamadas, uso_turno)

    def _turno(
        self,
        sesion: Sesion,
        texto: str,
        motivo: MotivoTurno,
        llamadas: list[LlamadaRealizada],
        uso: Uso,
        avisos: tuple[str, ...] = (),
    ) -> Turno:
        """Arma el turno con las tarjetas que siguen abiertas en la sesión y anota su costo.
        Todo turno pasa por aquí, termine bien o en un tope: así ningún gasto queda sin
        anotar."""
        if self._costos is not None:
            self._costos.anotar(
                sesion_id=sesion.id,
                modelo=self._adaptador.modelo,
                instrucciones=self._instrucciones.version,
                motivo=motivo,
                uso=uso,
                herramientas=len(llamadas),
                mensajes_procesados=mensajes_procesados(
                    (ll.herramienta, ll.argumentos.get("mensaje_id"), ll.estado)
                    for ll in llamadas
                ),
            )
        return Turno(texto, motivo, llamadas, uso, sesion.pendientes, avisos)

    # --- Guardarraíl de valores (D84 a D86) ------------------------------------------
    def _revisar(self, sesion: Sesion, texto: str) -> tuple[str, tuple[str, ...]]:
        """La respuesta del modelo lista para mostrar. Se revisa solo lo que se MUESTRA: el
        historial guarda la respuesta tal cual (D57)."""
        revision = revisar_respuesta(texto, self._fuentes(sesion))
        if revision.aviso is None:
            return revision.texto, ()
        registrar_guardarrail(
            sesion.contexto.ruta_log,
            sesion_id=sesion.id,
            regla="valores_no_verificados",
            cantidades=revision.ocultos,
        )
        return revision.texto, (revision.aviso,)

    def _fuentes(self, sesion: Sesion) -> list[str]:
        """Lo que el modelo recibió en la sesión (D86): el prompt, lo que escribió la
        analista, los resultados de las herramientas y los avisos del sistema. Lo que el
        propio modelo dijo antes NO cuenta: repetir un dato inventado no lo vuelve cierto."""
        fuentes = [self._instrucciones.texto]
        for mensaje in sesion.historial:
            if mensaje.rol == "asistente":
                continue
            for bloque in mensaje.bloques:
                if isinstance(bloque, Texto):
                    fuentes.append(bloque.texto)
                elif isinstance(bloque, ResultadoHerramienta):
                    fuentes.append(bloque.contenido)
        return fuentes

    # --- Herramientas pedidas por el modelo ----------------------------------------------
    def _atender(
        self,
        llamada: LlamadaHerramienta,
        sesion: Sesion,
        llamadas: list[LlamadaRealizada],
    ) -> ResultadoHerramienta:
        """Atiende UNA herramienta pedida por el modelo: la ejecuta o, si requiere
        aprobación, crea la tarjeta. Nunca lanza excepciones."""
        herramienta = self._registro.obtener(llamada.nombre)
        if herramienta is not None and herramienta.requiere_confirmacion:
            return self._crear_tarjeta(herramienta, llamada, sesion, llamadas)

        ctx = sesion.contexto
        resultado = self._registro.ejecutar(llamada.nombre, llamada.argumentos, ctx)
        # La frase del log se lee ANTES de escribir cualquier otra línea (ultimo_resumen
        # lee la última).
        resumen = ultimo_resumen(ctx.ruta_log, llamada.nombre) or resultado.error or "ok"
        estado: EstadoLlamada = "ok" if resultado.ok else "error"
        # El Resultado completo en JSON: {"ok": true, "data": …} o {"ok": false, "error": …}.
        # Sin el campo vacío (data o error), para no gastar tokens en nada.
        contenido = resultado.model_dump_json(exclude_none=True)

        # D87: ¿trae texto externo que parece una orden? Se marca y se procesa igual.
        fragmentos = buscar_ordenes(contenido)
        if fragmentos:
            contenido = marcar_resultado(contenido, fragmentos)
            registrar_guardarrail(
                ctx.ruta_log,
                sesion_id=sesion.id,
                regla="posible_orden",
                cantidades={"frases": len(fragmentos)},
                herramienta=llamada.nombre,
            )
        llamadas.append(
            LlamadaRealizada(
                llamada.nombre, llamada.argumentos, estado, resumen, parece_orden=bool(fragmentos)
            )
        )
        return ResultadoHerramienta(
            llamada_id=llamada.id, contenido=contenido, es_error=not resultado.ok
        )

    def _crear_tarjeta(
        self,
        herramienta: Herramienta,
        llamada: LlamadaHerramienta,
        sesion: Sesion,
        llamadas: list[LlamadaRealizada],
    ) -> ResultadoHerramienta:
        """D76: se valida todo y se arma la tarjeta, SIN ejecutar. Si algo está mal, no hay
        tarjeta: el modelo recibe el error y puede corregir el pedido."""
        ctx = sesion.contexto
        descripcion = herramienta.describir(llamada.argumentos, ctx)
        if not descripcion.ok or descripcion.data is None:
            error = descripcion.error or "no se pudo preparar la confirmación"
            _anotar(ctx, llamada.nombre, llamada.argumentos, ok=False, resumen=error)
            llamadas.append(LlamadaRealizada(llamada.nombre, llamada.argumentos, "error", error))
            contenido = Resultado[object](ok=False, error=error).model_dump_json()
            return ResultadoHerramienta(llamada_id=llamada.id, contenido=contenido, es_error=True)

        pendiente = sesion.nueva_pendiente(llamada.nombre, llamada.argumentos, descripcion.data)
        resumen = RESUMEN_PENDIENTE.format(id=pendiente.id)
        _anotar(ctx, llamada.nombre, llamada.argumentos, ok=False, resumen=resumen)
        llamadas.append(LlamadaRealizada(llamada.nombre, llamada.argumentos, "pendiente", resumen))
        aviso = MENSAJE_PENDIENTE.format(id=pendiente.id, tarjeta=pendiente.tarjeta)
        contenido = Resultado[object](ok=False, error=aviso).model_dump_json()
        return ResultadoHerramienta(llamada_id=llamada.id, contenido=contenido)

    # --- Lo que decide la analista ------------------------------------------------------
    def _ejecutar_aprobada(
        self, pendiente: ConfirmacionPendiente, sesion: Sesion, llamadas: list[LlamadaRealizada]
    ) -> None:
        """Aprobar: se ejecuta la acción guardada, con sus argumentos fijos (D77)."""
        ctx = sesion.contexto
        resultado = self._registro.ejecutar_aprobada(
            pendiente.herramienta, pendiente.argumentos, ctx
        )
        resumen = ultimo_resumen(ctx.ruta_log, pendiente.herramienta) or resultado.error or "ok"
        estado: EstadoLlamada = "ok" if resultado.ok else "error"
        llamadas.append(
            LlamadaRealizada(pendiente.herramienta, pendiente.argumentos, estado, resumen)
        )
        sesion.agregar_aviso(
            AVISO_APROBADA.format(
                id=pendiente.id,
                herramienta=pendiente.herramienta,
                resultado=resultado.model_dump_json(exclude_none=True),
            )
        )

    def _rechazar(
        self, pendiente: ConfirmacionPendiente, sesion: Sesion, llamadas: list[LlamadaRealizada]
    ) -> None:
        """Rechazar: no se ejecuta nada; queda en el log y el modelo recibe el aviso."""
        resumen = RESUMEN_RECHAZADA.format(id=pendiente.id)
        _anotar(sesion.contexto, pendiente.herramienta, pendiente.argumentos, False, resumen)
        llamadas.append(
            LlamadaRealizada(pendiente.herramienta, pendiente.argumentos, "rechazada", resumen)
        )
        sesion.agregar_aviso(AVISO_RECHAZADA.format(id=pendiente.id, tarjeta=pendiente.tarjeta))

    def _cancelar_pendientes(self, sesion: Sesion, llamadas: list[LlamadaRealizada]) -> None:
        """D80: un mensaje nuevo cancela las tarjetas abiertas. Nada se ejecuta."""
        canceladas = sesion.tomar_todas()
        for pendiente in canceladas:
            resumen = RESUMEN_CANCELADA.format(id=pendiente.id)
            _anotar(sesion.contexto, pendiente.herramienta, pendiente.argumentos, False, resumen)
            llamadas.append(
                LlamadaRealizada(pendiente.herramienta, pendiente.argumentos, "cancelada", resumen)
            )
        if canceladas:
            lista = " ".join(f"{p.id}: {p.tarjeta}" for p in canceladas)
            sesion.agregar_aviso(AVISO_CANCELADAS.format(lista=lista))

    # --- Varios ------------------------------------------------------------------------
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


def _anotar(
    ctx: Contexto, herramienta: str, argumentos: Mapping[str, object], ok: bool, resumen: str
) -> None:
    """Una línea en el log para algo que NO ejecutó la herramienta (tarjeta creada,
    rechazada o cancelada), para que todo pedido quede visible (CA4)."""
    mensaje_id = argumentos.get("mensaje_id")
    registrar_llamada(
        ctx.ruta_log,
        herramienta=herramienta,
        sesion_id=ctx.sesion_id,
        mensaje_id=mensaje_id if isinstance(mensaje_id, str) else None,
        ok=ok,
        resumen=resumen,
        nombres_sensibles=ctx.nombres_sensibles,
    )


def _unir(*partes: str) -> str:
    """Une los textos que no estén vacíos, separados por una línea en blanco."""
    return "\n\n".join(parte.strip() for parte in partes if parte.strip())


def nombres_de(llamadas: Sequence[LlamadaRealizada]) -> list[str]:
    """Los nombres de las herramientas llamadas, en orden (para las pruebas y el resumen)."""
    return [llamada.herramienta for llamada in llamadas]
