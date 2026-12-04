"""La sesión: todo lo que se recuerda de UNA conversación con la analista (Paso 13).

- `contexto`: lo que reciben las herramientas (fecha de hoy, carpeta out/, id de sesión).
- `historial`: los mensajes, en orden. SOLO CRECE (D57): un mensaje ya enviado no se edita
  ni se borra, porque la API rechaza la llamada si el razonamiento de Claude cambia.
- `uso`: los tokens gastados en toda la sesión, para el tope por sesión (D69).

La fecha de hoy (D70) se le dice al modelo con un mensaje de sistema al inicio. Detalle:
la API exige que un mensaje de sistema sea el último o vaya seguido de una respuesta del
asistente. Si la primera llamada al modelo fallara, el aviso quedaría seguido de otro mensaje
de la analista y la siguiente llamada sería rechazada. Por eso el aviso se ENVÍA en cada
intento (mensajes_para_enviar) pero solo se GUARDA cuando llega la primera respuesta
(agregar_respuesta). Así lo enviado y lo guardado siempre coinciden, en el mismo orden.
"""

import uuid
from collections.abc import Callable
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


class Sesion:
    def __init__(self, contexto: Contexto) -> None:
        if contexto.sesion_id is None:
            raise ValueError("el contexto de una sesión debe tener sesion_id")
        self.contexto = contexto
        self._historial: list[Mensaje] = []
        self._fecha_guardada = False  # ¿el aviso de la fecha ya está en el historial?
        self.uso = Uso()

    @classmethod
    def nueva(
        cls,
        *,
        hoy: date | None = None,
        raiz: Path = RAIZ_PROYECTO,
        carpeta_out: Path | None = None,
        reloj: Callable[[], datetime] | None = None,
    ) -> "Sesion":
        """Una sesión nueva con un id único. Sin `hoy`, usa la fecha del equipo; sin
        `carpeta_out`, escribe en <raiz>/out (la copia de trabajo de la analista)."""
        contexto = Contexto(
            raiz=raiz,
            hoy=hoy or date.today(),
            sesion_id=uuid.uuid4().hex[:12],
            carpeta_out=carpeta_out,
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
    def historial(self) -> tuple[Mensaje, ...]:
        """Una copia de solo lectura: el historial se cambia solo con los métodos de abajo."""
        return tuple(self._historial)

    def agregar_del_usuario(self, mensaje: Mensaje) -> None:
        """Lo que escribe la analista, o los resultados de las herramientas."""
        self._historial.append(mensaje)

    def agregar_respuesta(self, mensaje: Mensaje) -> None:
        """La respuesta del modelo. La primera vez, guarda antes el aviso de la fecha, que
        es exactamente lo que se le envió en esa llamada (ver mensajes_para_enviar)."""
        if not self._fecha_guardada:
            self._historial.append(Mensaje.del_sistema(aviso_de_fecha(self.hoy)))
            self._fecha_guardada = True
        self._historial.append(mensaje)

    def mensajes_para_enviar(self) -> list[Mensaje]:
        """Lo que se le envía al modelo: el historial y, mientras no haya respuesta todavía,
        el aviso de la fecha al final (detrás del mensaje de la analista)."""
        mensajes = list(self._historial)
        if not self._fecha_guardada:
            mensajes.append(Mensaje.del_sistema(aviso_de_fecha(self.hoy)))
        return mensajes

    def sumar_uso(self, uso: Uso) -> None:
        self.uso = self.uso.mas(uso)
