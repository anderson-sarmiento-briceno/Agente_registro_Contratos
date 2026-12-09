"""Los topes de la demo abierta (Paso 19, D116 a D119).

La demo no pide clave (sección 2 del plan): cualquiera con el enlace puede escribir. Para
que nadie la use para gastar sin límite, antes de CADA turno (un mensaje o un botón) se
revisan, en este orden:

    1. el día, para todo el servidor:  dólares gastados hoy · conversaciones nuevas hoy
    2. la conversación:                dólares gastados · mensajes
    3. el visitante (su IP):           conversaciones nuevas hoy · mensajes hoy

Si alguno ya se alcanzó, la API responde 429 con un mensaje en español que dice cuál y
cuándo se libera (D117). Los de la conversación no se liberan: hay que empezar otra.

- Los dólares se revisan ANTES del turno, con lo ya gastado (D118): un turno empezado no se
  corta a la mitad, así que el tope se puede pasar como mucho por lo de un turno.
- "Día" es el día UTC: los contadores vuelven a cero a medianoche UTC (7 p. m. en Colombia).
- La IP solo vive en memoria, en este objeto (D119): no va al log ni a costos.jsonl. Si el
  servidor se reinicia, los contadores por visitante vuelven a cero; el gasto y las
  conversaciones del día se recuperan de out/costos.jsonl.
"""

import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from registro_contratos.agente.registro_costos import LineaCosto
from registro_contratos.config import Configuracion

ORIGEN_WEB = "web"  # solo cuenta lo de la web: el chat de la terminal es del equipo
LIBERA = "Se libera a medianoche UTC (7 p. m. hora de Colombia)."
EMPIECE_OTRA = "Empiece una conversación nueva: lo que ya quedó registrado se conserva."

MENSAJE_USD_DIA = (
    "La demostración llegó a su límite de gasto de hoy (US${tope:.2f}) y no atiende más "
    "mensajes por ahora. " + LIBERA
)
MENSAJE_CONVERSACIONES_DIA = (
    "Hoy ya se abrieron las {tope} conversaciones que permite la demostración. " + LIBERA
)
MENSAJE_USD_SESION = (
    "Esta conversación llegó a su límite de gasto (US${tope:.2f}). " + EMPIECE_OTRA
)
MENSAJE_MENSAJES_SESION = (
    "Esta conversación llegó a su límite de {tope} mensajes (los botones cuentan). "
    + EMPIECE_OTRA
)
MENSAJE_CONVERSACIONES_VISITANTE = (
    "Desde su conexión ya se abrieron {tope} conversaciones hoy, el máximo de la "
    "demostración. Puede seguir en una de las que ya tiene abiertas. " + LIBERA
)
MENSAJE_MENSAJES_VISITANTE = (
    "Desde su conexión ya se enviaron {tope} mensajes hoy, el máximo de la demostración. "
    + LIBERA
)


@dataclass(frozen=True)
class TopesDemo:
    conversaciones_visitante_dia: int = 5
    mensajes_visitante_dia: int = 60
    mensajes_sesion: int = 40
    usd_sesion: float = 0.05
    conversaciones_dia: int = 100
    usd_dia: float = 1.00

    @classmethod
    def desde_configuracion(cls, config: Configuracion) -> "TopesDemo":
        return cls(
            conversaciones_visitante_dia=config.api_tope_conversaciones_visitante_dia,
            mensajes_visitante_dia=config.api_tope_mensajes_visitante_dia,
            mensajes_sesion=config.api_tope_mensajes_sesion,
            usd_sesion=config.api_tope_usd_sesion,
            conversaciones_dia=config.api_tope_conversaciones_dia,
            usd_dia=config.api_tope_usd_dia,
        )


class TopeAlcanzado(Exception):
    """Un tope ya se alcanzó. `segundos`: cuánto falta para que se libere (para el
    encabezado Retry-After), o None si no se libera solo (los de la conversación)."""

    def __init__(self, mensaje: str, segundos: int | None) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.segundos = segundos


@dataclass
class _Visitante:
    conversaciones: int = 0
    mensajes: int = 0


class Limites:
    def __init__(
        self,
        topes: TopesDemo,
        *,
        gasto_previo: Iterable[LineaCosto] = (),
        reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        # `reloj` se inyecta para que las pruebas puedan pasar al día siguiente sin esperar.
        self._topes = topes
        self._reloj = reloj
        self._candado = threading.Lock()  # FastAPI atiende pedidos en varios hilos
        self._dia = self._hoy()
        # Lo de hoy que ya quedó en out/costos.jsonl (por ejemplo, antes de un reinicio).
        de_hoy = [
            linea
            for linea in gasto_previo
            if linea.dia == self._dia and linea.origen == ORIGEN_WEB
        ]
        self._usd_dia = sum(linea.costo_usd or 0.0 for linea in de_hoy)
        self._conversaciones_dia = len({linea.sesion for linea in de_hoy})
        self._visitantes: dict[str, _Visitante] = {}

    @property
    def gastado_hoy(self) -> float:
        with self._candado:
            self._al_dia()
            return self._usd_dia

    def reservar(
        self, visitante: str, *, nueva: bool, mensajes_sesion: int, usd_sesion: float
    ) -> None:
        """Revisa los topes para UN turno y, si se puede, lo cuenta. Lanza TopeAlcanzado si
        no. `nueva`: el turno abre una conversación. `mensajes_sesion` y `usd_sesion`: lo
        que ya lleva la conversación (0 si es nueva)."""
        with self._candado:
            self._al_dia()
            hasta_manana = self._segundos_hasta_manana()
            topes = self._topes
            cuenta = self._visitantes.setdefault(visitante, _Visitante())
            # 1. El día, para todo el servidor.
            if self._usd_dia >= topes.usd_dia:
                raise TopeAlcanzado(MENSAJE_USD_DIA.format(tope=topes.usd_dia), hasta_manana)
            if nueva and self._conversaciones_dia >= topes.conversaciones_dia:
                raise TopeAlcanzado(
                    MENSAJE_CONVERSACIONES_DIA.format(tope=topes.conversaciones_dia),
                    hasta_manana,
                )
            # 2. La conversación.
            if usd_sesion >= topes.usd_sesion:
                raise TopeAlcanzado(MENSAJE_USD_SESION.format(tope=topes.usd_sesion), None)
            if mensajes_sesion >= topes.mensajes_sesion:
                raise TopeAlcanzado(
                    MENSAJE_MENSAJES_SESION.format(tope=topes.mensajes_sesion), None
                )
            # 3. El visitante.
            if nueva and cuenta.conversaciones >= topes.conversaciones_visitante_dia:
                raise TopeAlcanzado(
                    MENSAJE_CONVERSACIONES_VISITANTE.format(
                        tope=topes.conversaciones_visitante_dia
                    ),
                    hasta_manana,
                )
            if cuenta.mensajes >= topes.mensajes_visitante_dia:
                raise TopeAlcanzado(
                    MENSAJE_MENSAJES_VISITANTE.format(tope=topes.mensajes_visitante_dia),
                    hasta_manana,
                )
            # Todo bien: se cuenta el turno.
            cuenta.mensajes += 1
            if nueva:
                cuenta.conversaciones += 1
                self._conversaciones_dia += 1

    def sumar_gasto(self, usd: float | None) -> None:
        """Suma lo que costó un turno (None = tarifa desconocida: no suma)."""
        if usd is None:
            return
        with self._candado:
            self._al_dia()
            self._usd_dia += usd

    # --- El día -------------------------------------------------------------------------
    def _hoy(self) -> date:
        return self._reloj().astimezone(UTC).date()

    def _al_dia(self) -> None:
        """Si cambió el día (UTC), todos los contadores vuelven a cero."""
        hoy = self._hoy()
        if hoy != self._dia:
            self._dia = hoy
            self._usd_dia = 0.0
            self._conversaciones_dia = 0
            self._visitantes.clear()

    def _segundos_hasta_manana(self) -> int:
        ahora = self._reloj().astimezone(UTC)
        manana = datetime.combine(ahora.date() + timedelta(days=1), time(0), tzinfo=UTC)
        return max(1, int((manana - ahora).total_seconds()))
