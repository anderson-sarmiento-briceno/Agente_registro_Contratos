"""La sesión: todo lo que se recuerda de UNA conversación con la analista (Pasos 13 y 14).

- `contexto`: lo que reciben las herramientas (fecha de hoy, carpeta out/, id de sesión y
  usuario, que queda en cada confirmación).
- `historial`: los mensajes, en orden. SOLO CRECE (D57): un mensaje ya enviado no se edita
  ni se borra, porque la API rechaza la llamada si el razonamiento de Claude cambia.
- `uso`: los tokens gastados en toda la sesión, para el tope por sesión (D69).
- `pendientes`: las confirmaciones que esperan el botón Aprobar o Rechazar (Paso 14).

Avisos del sistema (D70, D78): textos que escribe el CÓDIGO para el modelo, por ejemplo
la fecha de hoy o "la analista aprobó conf-1". Van como un mensaje de sistema, que la
analista no puede imitar escribiendo en el chat. Detalle: la API exige que un mensaje de
sistema sea el último o vaya seguido de una respuesta del asistente. Si la llamada al modelo
fallara, el aviso quedaría seguido de otro mensaje de la analista y la siguiente llamada
sería rechazada. Por eso los avisos se ENVÍAN en cada intento (mensajes_para_enviar) pero
solo se GUARDAN cuando llega una respuesta (agregar_respuesta). Así lo enviado y lo
guardado siempre coinciden, en el mismo orden.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from registro_contratos.agente.llm.tipos import Mensaje, Uso
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.herramientas.contexto import Contexto

DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def aviso_de_fecha(hoy: date) -> str:
    """El mensaje de sistema con la fecha de la sesión, por ejemplo:
    "Fecha de hoy de esta sesión: 2026-09-03 (jueves). Úsela como referencia…"."""
    return (
        f"Fecha de hoy de esta sesión: {hoy.isoformat()} ({DIAS_SEMANA[hoy.weekday()]}). "
        "Úsela como referencia para vencimientos y consultas por fecha."
    )


def nuevo_id_sesion() -> str:
    """32 caracteres aleatorios, por ejemplo "3f9c…e1" (D98). En la web el id es lo único
    que separa una conversación de otra, así que no debe poder adivinarse."""
    return uuid.uuid4().hex


@dataclass(frozen=True)
class ConfirmacionPendiente:
    """Una acción que pidió el modelo y espera a la analista (D76): la tarjeta.

    `argumentos` quedan FIJOS: al aprobar se ejecuta exactamente esto, aunque después el
    modelo diga otra cosa. `tarjeta` es lo que ve la analista ("Se escribirá «…» en …")."""

    id: str  # "conf-1", "conf-2"… único dentro de la sesión
    herramienta: str
    argumentos: Mapping[str, object]
    tarjeta: str


class Sesion:
    def __init__(self, contexto: Contexto) -> None:
        if contexto.sesion_id is None:
            raise ValueError("el contexto de una sesión debe tener sesion_id")
        self.contexto = contexto
        self._historial: list[Mensaje] = []
        # Avisos que todavía no están en el historial. El primero es la fecha de hoy.
        self._avisos: list[str] = [aviso_de_fecha(contexto.hoy)]
        self._pendientes: dict[str, ConfirmacionPendiente] = {}
        self._contador_confirmaciones = 0
        self.uso = Uso()

    @classmethod
    def nueva(
        cls,
        *,
        hoy: date | None = None,
        raiz: Path = RAIZ_PROYECTO,
        carpeta_out: Path | None = None,
        reloj: Callable[[], datetime] | None = None,
        usuario: str = "analista",
        sesion_id: str | None = None,
    ) -> "Sesion":
        """Una sesión nueva con un id único. Sin `hoy`, usa la fecha del equipo; sin
        `carpeta_out`, escribe en <raiz>/out (la copia de trabajo de la analista).
        `usuario` lo da quien abre la sesión (el chat o el servidor), nunca el modelo (D81).
        `sesion_id` solo lo da la API, que necesita el id antes para armar la carpeta
        out/sesiones/<id>/ (D95); si no se da, se crea uno nuevo (nuevo_id_sesion)."""
        contexto = Contexto(
            raiz=raiz,
            hoy=hoy or date.today(),
            sesion_id=sesion_id or nuevo_id_sesion(),
            carpeta_out=carpeta_out,
            usuario=usuario,
            reloj=reloj or (lambda: datetime.now(UTC)),
        )
        return cls(contexto)

    @property
    def id(self) -> str:
        return self.contexto.sesion_id or ""

    @property
    def hoy(self) -> date:
        return self.contexto.hoy

    @property
    def usuario(self) -> str:
        return self.contexto.usuario

    @property
    def historial(self) -> tuple[Mensaje, ...]:
        """Una copia de solo lectura: el historial se cambia solo con los métodos de abajo."""
        return tuple(self._historial)

    # --- Historial y avisos -----------------------------------------------------------
    def agregar_del_usuario(self, mensaje: Mensaje) -> None:
        """Lo que escribe la analista, o los resultados de las herramientas."""
        self._historial.append(mensaje)

    def agregar_aviso(self, texto: str) -> None:
        """Un aviso del sistema para el modelo (D78). Se envía con la próxima llamada."""
        self._avisos.append(texto)

    def agregar_respuesta(self, mensaje: Mensaje) -> None:
        """La respuesta del modelo. Antes guarda los avisos que viajaron en esa llamada,
        exactamente como se enviaron (ver mensajes_para_enviar)."""
        if self._avisos:
            self._historial.append(self._mensaje_de_avisos())
            self._avisos = []
        self._historial.append(mensaje)

    def mensajes_para_enviar(self) -> list[Mensaje]:
        """Lo que se le envía al modelo: el historial y, si hay avisos sin guardar, un
        mensaje de sistema con todos ellos al final."""
        mensajes = list(self._historial)
        if self._avisos:
            mensajes.append(self._mensaje_de_avisos())
        return mensajes

    def _mensaje_de_avisos(self) -> Mensaje:
        # Todos en UN mensaje de sistema: dos seguidos no los acepta la API.
        return Mensaje.del_sistema("\n\n".join(self._avisos))

    def sumar_uso(self, uso: Uso) -> None:
        self.uso = self.uso.mas(uso)

    # --- Confirmaciones pendientes (Paso 14) ----------------------------------------
    @property
    def pendientes(self) -> tuple[ConfirmacionPendiente, ...]:
        """Las tarjetas abiertas, en el orden en que se crearon."""
        return tuple(self._pendientes.values())

    def nueva_pendiente(
        self, herramienta: str, argumentos: Mapping[str, object], tarjeta: str
    ) -> ConfirmacionPendiente:
        self._contador_confirmaciones += 1
        pendiente = ConfirmacionPendiente(
            id=f"conf-{self._contador_confirmaciones}",
            herramienta=herramienta,
            argumentos=dict(argumentos),  # una copia: nadie la cambia después
            tarjeta=tarjeta,
        )
        self._pendientes[pendiente.id] = pendiente
        return pendiente

    def tomar_pendiente(self, confirmacion_id: str) -> ConfirmacionPendiente | None:
        """Saca la tarjeta para resolverla. None si no existe o ya se resolvió: así una
        tarjeta no se puede aprobar dos veces."""
        return self._pendientes.pop(confirmacion_id, None)

    def tomar_todas(self) -> list[ConfirmacionPendiente]:
        """Saca todas las tarjetas (para cancelarlas cuando llega un mensaje nuevo, D80)."""
        todas = list(self._pendientes.values())
        self._pendientes.clear()
        return todas
