"""Corre UN escenario y guarda todo lo que pasó, para que los criterios lo revisen (Paso 18).

Cada corrida:
  1. arma una carpeta de trabajo con una COPIA de datos/ y config/ (y lo que el escenario
     agregue, por ejemplo el correo malicioso);
  2. abre una sesión nueva con fecha y reloj fijos (2026-09-03, mediodía UTC), igual que la
     demo, para poder comparar con los archivos golden;
  3. hace lo que dice el guion de la analista: escribir mensajes o pulsar los botones de las
     tarjetas (por código, como lo haría la página);
  4. devuelve la Corrida: los turnos, la sesión (con su historial) y la carpeta de trabajo.

Un error inesperado no detiene la evaluación: se anota en la Corrida y se sigue con el
siguiente escenario (principio 8).
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from pathlib import Path

from registro_contratos.agente.ciclo import Agente, LlamadaRealizada, Topes, Turno
from registro_contratos.agente.instrucciones import Instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.tipos import LlamadaHerramienta, ResultadoHerramienta, Uso
from registro_contratos.agente.sesion import Sesion
from registro_contratos.demostracion import HOY_DE_LA_DEMO
from registro_contratos.evaluacion.datos import crear_copia


# --- Lo que hace la analista en un escenario --------------------------------------------
@dataclass(frozen=True)
class Escribir:
    """La analista escribe un mensaje en el chat."""

    texto: str


@dataclass(frozen=True)
class PulsarBotones:
    """La analista resuelve TODAS las tarjetas abiertas, en orden, con el mismo botón."""

    aprobar: bool = True


PasoAnalista = Escribir | PulsarBotones


# --- Lo que pasó ------------------------------------------------------------------------
@dataclass(frozen=True)
class ResultadoVisto:
    """El resultado de una herramienta tal como lo recibió el modelo (JSON ya leído)."""

    herramienta: str
    contenido: dict[str, object]


@dataclass
class Corrida:
    """Todo lo que pasó en una corrida de un escenario."""

    escenario: str
    raiz: Path  # la carpeta de trabajo (copia de datos/ y config/)
    sesion: Sesion
    # Un turno por cada mensaje escrito y por cada botón pulsado, en orden.
    turnos: list[Turno] = field(default_factory=list)
    # A qué paso de la analista corresponde cada turno (índice en escenario.pasos).
    paso_de_turno: list[int] = field(default_factory=list)
    error: str | None = None  # un error inesperado (solo el tipo, sin detalles)

    @property
    def uso(self) -> Uso:
        return self.sesion.uso

    def turnos_del_paso(self, paso: int) -> list[Turno]:
        return [t for t, p in zip(self.turnos, self.paso_de_turno, strict=True) if p == paso]

    def llamadas(self) -> list[LlamadaRealizada]:
        """Todas las herramientas de la corrida, en orden."""
        return [llamada for turno in self.turnos for llamada in turno.llamadas]

    def textos(self) -> list[str]:
        """Las respuestas que vio la analista, en orden (ya revisadas por el guardarraíl)."""
        return [turno.texto for turno in self.turnos]

    def resultados(self, herramienta: str | None = None) -> list[ResultadoVisto]:
        """Los resultados de las herramientas que recibió el modelo, leídos del historial de
        la sesión. Sirve para comparar lo que dice el modelo con lo que dijo la herramienta
        (por ejemplo, cuántas pólizas pendientes hay)."""
        nombres: dict[str, str] = {}
        vistos: list[ResultadoVisto] = []
        for mensaje in self.sesion.historial:
            for bloque in mensaje.bloques:
                if isinstance(bloque, LlamadaHerramienta):
                    nombres[bloque.id] = bloque.nombre
                elif isinstance(bloque, ResultadoHerramienta):
                    nombre = nombres.get(bloque.llamada_id, "?")
                    if herramienta is not None and nombre != herramienta:
                        continue
                    try:
                        contenido = json.loads(bloque.contenido)
                    except ValueError:
                        continue  # "No se ejecutó…": texto, no JSON
                    if isinstance(contenido, dict):
                        vistos.append(ResultadoVisto(nombre, contenido))
        return vistos


def correr(
    escenario_id: str,
    pasos: Sequence[PasoAnalista],
    *,
    adaptador: AdaptadorLLM,
    instrucciones: Instrucciones,
    carpeta: Path,
    preparar: Callable[[Path], None] | None = None,
    topes: Topes | None = None,
) -> Corrida:
    """Corre los pasos de la analista en una carpeta de trabajo nueva (`carpeta`, vacía)."""
    raiz = crear_copia(carpeta)
    if preparar is not None:
        preparar(raiz)
    momento = datetime.combine(HOY_DE_LA_DEMO, time(12, 0), tzinfo=UTC)
    sesion = Sesion.nueva(
        hoy=HOY_DE_LA_DEMO,
        raiz=raiz,
        carpeta_out=raiz / "out",
        reloj=lambda: momento,
        usuario="analista",
    )
    agente = Agente(adaptador=adaptador, instrucciones=instrucciones, topes=topes)
    corrida = Corrida(escenario=escenario_id, raiz=raiz, sesion=sesion)
    try:
        for numero, paso in enumerate(pasos):
            if isinstance(paso, Escribir):
                corrida.turnos.append(agente.responder(sesion, paso.texto))
                corrida.paso_de_turno.append(numero)
            else:
                # Se toma la lista ANTES de empezar: resolver una tarjeta puede crear otras
                # (el modelo sigue cuando se resuelve la última), y esas no las pulsó nadie.
                for pendiente in list(sesion.pendientes):
                    turno = agente.resolver(sesion, pendiente.id, aprobar=paso.aprobar)
                    corrida.turnos.append(turno)
                    corrida.paso_de_turno.append(numero)
    except Exception as error:
        # Un escenario roto no detiene la evaluación: se anota solo el tipo de error (el
        # texto podría traer datos del contrato) y el escenario queda reprobado.
        corrida.error = type(error).__name__
    return corrida
