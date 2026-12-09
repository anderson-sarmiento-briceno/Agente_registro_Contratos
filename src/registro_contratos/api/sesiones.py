"""Las conversaciones abiertas en el servidor, en memoria (Paso 16, D94).

Cada conversación (sesión) guarda TODO lo que el agente necesita para seguir: el historial
del modelo (que solo crece, D57), las tarjetas abiertas y los avisos sin enviar. Por eso
se guarda el objeto Sesion completo, tal cual, y no una copia "resumida".

Reglas (D94):
- como máximo `maximo` conversaciones a la vez: si se llena, una nueva recibe 503;
- una conversación sin uso por `minutos` vence y se olvida (la siguiente vez, 404);
- UN turno a la vez por conversación: si llega otro mientras el modelo trabaja, 409.
  Sin esto, dos pestañas podrían mezclar el historial y la API del modelo lo rechazaría.

En memoria quiere decir que, si el servidor se reinicia, las conversaciones se pierden
(lo ya registrado en out/ se conserva). Es suficiente para el piloto; guardarlas en disco
o en una base de datos es parte de "escalar" (Parte C).
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from registro_contratos.agente.sesion import Sesion
from registro_contratos.api.esquemas import EntradaConversacion


class SinCupo(Exception):
    """Ya hay el máximo de conversaciones abiertas."""


class SesionNoEncontrada(Exception):
    """El id no existe, o la conversación venció."""


class SesionOcupada(Exception):
    """La conversación está atendiendo otro turno."""


@dataclass
class Conversacion:
    """Una conversación abierta: la sesión del agente y lo que vio la analista (D96)."""

    sesion: Sesion
    ultimo_uso: float  # segundos del reloj del almacén (monotónico)
    transcripcion: list[EntradaConversacion] = field(default_factory=list)
    # Mensajes y botones atendidos, para el tope por conversación (Paso 19, D116).
    mensajes: int = 0
    # El candado del turno: lo tiene quien está atendiendo un mensaje o un botón.
    _candado: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def ocupada(self) -> bool:
        return self._candado.locked()


class AlmacenSesiones:
    def __init__(
        self,
        *,
        maximo: int,
        minutos: int,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        # `reloj` se inyecta para que las pruebas puedan "adelantar" el tiempo y probar el
        # vencimiento sin esperar dos horas. time.monotonic no salta si cambia la hora del
        # equipo (por ejemplo, al pasar a horario de verano).
        self._maximo = maximo
        self._vence_en = minutos * 60
        self._reloj = reloj
        self._conversaciones: dict[str, Conversacion] = {}
        # Protege el diccionario: FastAPI atiende varios pedidos a la vez en hilos distintos.
        self._candado = threading.Lock()

    def __len__(self) -> int:
        with self._candado:
            return len(self._conversaciones)

    def crear(self, fabricar: Callable[[], Sesion]) -> Conversacion:
        """Abre una conversación nueva con la sesión que arma `fabricar`.
        Lanza SinCupo si ya hay el máximo (después de olvidar las vencidas)."""
        with self._candado:
            ahora = self._reloj()
            self._olvidar_vencidas(ahora)
            if len(self._conversaciones) >= self._maximo:
                raise SinCupo
            conversacion = Conversacion(sesion=fabricar(), ultimo_uso=ahora)
            self._conversaciones[conversacion.sesion.id] = conversacion
            return conversacion

    def obtener(self, sesion_id: str) -> Conversacion:
        """La conversación con ese id, y la marca como usada ahora.
        Lanza SesionNoEncontrada si no existe o venció."""
        with self._candado:
            ahora = self._reloj()
            self._olvidar_vencidas(ahora)
            conversacion = self._conversaciones.get(sesion_id)
            if conversacion is None:
                raise SesionNoEncontrada
            conversacion.ultimo_uso = ahora
            return conversacion

    @contextmanager
    def turno(self, conversacion: Conversacion) -> Iterator[None]:
        """Reserva la conversación mientras se atiende UN turno (D94).
        Lanza SesionOcupada si ya hay otro turno en curso; no espera."""
        if not conversacion._candado.acquire(blocking=False):
            raise SesionOcupada
        try:
            yield
        finally:
            # El turno puede tardar (el modelo responde en segundos): cuenta desde el final.
            conversacion.ultimo_uso = self._reloj()
            conversacion._candado.release()

    def _olvidar_vencidas(self, ahora: float) -> None:
        """Quita las conversaciones sin uso por más de `minutos`. Una que está atendiendo un
        turno no se quita aunque lleve rato: está en uso. Sus archivos en out/ se quedan
        (D95): la limpieza de disco se decide en el despliegue (Paso 20)."""
        vencidas = [
            sesion_id
            for sesion_id, conversacion in self._conversaciones.items()
            if ahora - conversacion.ultimo_uso > self._vence_en and not conversacion.ocupada
        ]
        for sesion_id in vencidas:
            del self._conversaciones[sesion_id]
