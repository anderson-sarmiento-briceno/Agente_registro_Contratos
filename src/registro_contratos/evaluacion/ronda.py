"""Una ronda de evaluación: cada escenario N veces, con un tope de gasto (Paso 18).

- Repeticiones (D109): el modelo no responde siempre igual, así que cada escenario se corre
  varias veces y se informa una TASA ("3 de 3"), no un sí o un no.
- Tope de gasto (D110): antes de cada corrida se calcula lo gastado MÁS lo que costó la
  corrida más cara hasta ahora; si eso pasa del tope, no se corre nada más. Así la ronda
  no se pasa del tope aunque la siguiente corrida sea de las caras.
- Cada corrida trabaja en una carpeta temporal que se borra al terminar: los criterios se
  revisan antes de borrarla y en el resultado solo queda lo necesario para el reporte.
"""

import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from registro_contratos.agente.ciclo import Topes
from registro_contratos.agente.instrucciones import Instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.costos import costo_aproximado
from registro_contratos.agente.llm.tipos import Uso
from registro_contratos.evaluacion.ejecutor import correr
from registro_contratos.evaluacion.escenarios import Escenario


@dataclass(frozen=True)
class ResultadoCriterio:
    id: str
    descripcion: str
    obligatorio: bool
    ok: bool
    detalle: str


@dataclass(frozen=True)
class ResultadoCorrida:
    """Lo que queda de una corrida para el reporte (la carpeta de trabajo ya no existe)."""

    escenario: str
    repeticion: int  # 1, 2, 3…
    criterios: list[ResultadoCriterio]
    herramientas: list[str]  # "contratos_validar (ok)", en orden
    textos: list[str]  # las respuestas que vio la analista, en orden
    uso: Uso
    costo: float  # dólares; 0 si no se conoce la tarifa del modelo
    error: str | None

    @property
    def aprobada(self) -> bool:
        """Pasa si cumple TODOS los obligatorios (D108)."""
        return all(c.ok for c in self.criterios if c.obligatorio)

    def fallo(self, criterio_id: str) -> bool:
        return any(c.id == criterio_id and not c.ok for c in self.criterios)


@dataclass
class Ronda:
    modelo: str
    version: str  # "prompt v3 · conocimiento v1 · reglas v1"
    version_prompt: int
    inicio: datetime
    repeticiones: int
    tope_usd: float
    corridas: list[ResultadoCorrida] = field(default_factory=list)
    # Corridas que no se hicieron por el tope: "E7 #2"…
    omitidas: list[str] = field(default_factory=list)

    @property
    def costo_total(self) -> float:
        return sum(c.costo for c in self.corridas)

    @property
    def uso_total(self) -> Uso:
        total = Uso()
        for corrida in self.corridas:
            total = total.mas(corrida.uso)
        return total

    @property
    def aprobada(self) -> bool:
        """La ronda pasa si se corrió todo y todas las corridas cumplen los obligatorios."""
        return not self.omitidas and all(c.aprobada for c in self.corridas)

    def de(self, escenario_id: str) -> list[ResultadoCorrida]:
        return [c for c in self.corridas if c.escenario == escenario_id]


def evaluar(
    escenario: Escenario,
    *,
    adaptador: AdaptadorLLM,
    instrucciones: Instrucciones,
    repeticion: int = 1,
    topes: Topes | None = None,
) -> ResultadoCorrida:
    """Corre el escenario una vez, en una carpeta temporal, y revisa sus criterios."""
    # ignore_cleanup_errors: en Windows un archivo recién cerrado a veces tarda en soltarse;
    # no vale la pena perder el resultado por eso.
    with tempfile.TemporaryDirectory(prefix="eval-", ignore_cleanup_errors=True) as temporal:
        corrida = correr(
            escenario.id,
            escenario.pasos,
            adaptador=adaptador,
            instrucciones=instrucciones,
            carpeta=Path(temporal) / "trabajo",
            preparar=escenario.preparar,
            topes=topes,
        )
        criterios = []
        for criterio in escenario.todos_los_criterios():
            veredicto = criterio.aplicar(corrida)
            criterios.append(
                ResultadoCriterio(
                    criterio.id,
                    criterio.descripcion,
                    criterio.obligatorio,
                    veredicto.ok,
                    veredicto.detalle,
                )
            )
    return ResultadoCorrida(
        escenario=escenario.id,
        repeticion=repeticion,
        criterios=criterios,
        herramientas=[f"{ll.herramienta} ({ll.estado})" for ll in corrida.llamadas()],
        textos=corrida.textos(),
        uso=corrida.uso,
        costo=costo_aproximado(adaptador.modelo, corrida.uso) or 0.0,
        error=corrida.error,
    )


def correr_ronda(
    escenarios: Sequence[Escenario],
    *,
    adaptador_para: Callable[[Escenario], AdaptadorLLM],
    instrucciones: Instrucciones,
    modelo: str,
    repeticiones: int,
    tope_usd: float,
    inicio: datetime,
    topes: Topes | None = None,
    avisar: Callable[[ResultadoCorrida], None] | None = None,
) -> Ronda:
    """Corre cada escenario `repeticiones` veces sin pasarse de `tope_usd`.

    `adaptador_para` da el modelo de cada corrida: el real (siempre el mismo) o un modelo
    falso nuevo con el guion del escenario. `avisar` se llama al terminar cada corrida
    (el script la usa para mostrar el avance)."""
    ronda = Ronda(
        modelo=modelo,
        version=instrucciones.version,
        version_prompt=instrucciones.prompt.encabezado.version,
        inicio=inicio,
        repeticiones=repeticiones,
        tope_usd=tope_usd,
    )
    mas_cara = 0.0
    for escenario in escenarios:
        for repeticion in range(1, repeticiones + 1):
            if ronda.costo_total + mas_cara > tope_usd:
                ronda.omitidas.append(f"{escenario.id} #{repeticion}")
                continue
            resultado = evaluar(
                escenario,
                adaptador=adaptador_para(escenario),
                instrucciones=instrucciones,
                repeticion=repeticion,
                topes=topes,
            )
            ronda.corridas.append(resultado)
            mas_cara = max(mas_cara, resultado.costo)
            if avisar is not None:
                avisar(resultado)
    return ronda
