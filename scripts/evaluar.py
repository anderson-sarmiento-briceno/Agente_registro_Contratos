"""Evaluaciones del agente (Paso 18).

Con el modelo REAL (gasta dinero: pedir aprobación antes de correrlo):

    uv run python scripts/evaluar.py                      # E1 a E11, 3 veces cada uno
    uv run python scripts/evaluar.py --escenario E6 --repeticiones 1
    uv run python scripts/evaluar.py --tope-usd 0.05

Sin modelo (gratis; lo corre el CI, D111):

    uv run python scripts/evaluar.py --sin-modelo

  Cada escenario se corre con su guion BUENO (debe cumplir todo lo obligatorio) y con su
  guion MALO (debe fallar justo en el criterio esperado). Así se comprueba que el evaluador
  detecta los errores antes de gastar un peso con el modelo real.

El reporte queda en evals/reportes/<fecha-hora>-prompt-vN.md y .json (con --sin-modelo,
en out/evals/). Sale con código 1 si algo obligatorio falla.
"""

import argparse
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from registro_contratos.agente.ciclo import Topes
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.falso import MODELO_FALSO, ModeloFalso
from registro_contratos.agente.llm.proveedor_anthropic import ProveedorAnthropic
from registro_contratos.agente.llm.tipos import ErrorLLM
from registro_contratos.config import RAIZ_PROYECTO, Configuracion
from registro_contratos.evaluacion.escenarios import ESCENARIOS, Escenario
from registro_contratos.evaluacion.reporte import guardar
from registro_contratos.evaluacion.ronda import ResultadoCorrida, correr_ronda, evaluar

CARPETA_REPORTES = RAIZ_PROYECTO / "evals" / "reportes"
CARPETA_SIN_MODELO = RAIZ_PROYECTO / "out" / "evals"
# Costo aproximado de UNA corrida de cada escenario con claude-haiku-5-5, según las pruebas
# reales anteriores (solo para avisar antes de empezar; el tope es el que manda).
ESTIMADO_USD = {"E1": 0.006, "E2": 0.005, "E3": 0.005}
ESTIMADO_OTROS_USD = 0.002


def leer_opciones(argumentos: list[str] | None) -> argparse.Namespace:
    lector = argparse.ArgumentParser(description="Evaluaciones del agente (Paso 18).")
    lector.add_argument(
        "--escenario",
        action="append",
        choices=sorted(ESCENARIOS),
        help="solo este escenario (se puede repetir); por defecto, todos",
    )
    lector.add_argument(
        "--repeticiones", type=int, default=3, help="veces que se corre cada escenario"
    )
    lector.add_argument(
        "--tope-usd", type=float, default=0.15, help="gasto máximo de la ronda, en dólares"
    )
    lector.add_argument(
        "--sin-modelo", action="store_true", help="usar los guiones del modelo falso (gratis)"
    )
    lector.add_argument("--salida", type=Path, default=None, help="carpeta del reporte")
    opciones = lector.parse_args(argumentos)
    if opciones.repeticiones < 1:
        lector.error("--repeticiones debe ser 1 o más")
    if opciones.tope_usd <= 0:
        lector.error("--tope-usd debe ser mayor que 0")
    return opciones


def guion_bueno(escenario: Escenario) -> AdaptadorLLM:
    """Un modelo falso NUEVO por corrida: el guion se va consumiendo."""
    return ModeloFalso(escenario.guion_bueno)


def siempre(adaptador: AdaptadorLLM) -> Callable[[Escenario], AdaptadorLLM]:
    """El mismo modelo (el real) para todas las corridas."""

    def dar(escenario: Escenario) -> AdaptadorLLM:
        return adaptador

    return dar


def legible(ruta: Path) -> str:
    """La ruta relativa al proyecto si está dentro; si no, completa."""
    try:
        return ruta.resolve().relative_to(RAIZ_PROYECTO).as_posix()
    except ValueError:
        return str(ruta)


def mostrar(resultado: ResultadoCorrida) -> None:
    """Una línea por corrida, con las herramientas en el orden en que se llamaron."""
    marca = "✅" if resultado.aprobada else "❌"
    print(
        f"{marca} {resultado.escenario} #{resultado.repeticion} · {resultado.uso.total} tokens "
        f"· US${resultado.costo:.4f}"
    )
    print(f"    herramientas: {' → '.join(resultado.herramientas) or 'ninguna'}")
    for criterio in resultado.criterios:
        if not criterio.ok:
            tipo = "obligatorio" if criterio.obligatorio else "deseable"
            print(f"    ✗ {criterio.id} ({tipo}): {criterio.detalle}")


def revisar_guiones_malos(escenarios: list[Escenario], instrucciones: Instrucciones) -> bool:
    """Cada guion malo debe fallar en su criterio esperado (si no, el criterio no sirve)."""
    todo_bien = True
    for escenario in escenarios:
        resultado = evaluar(
            escenario, adaptador=ModeloFalso(escenario.guion_malo), instrucciones=instrucciones
        )
        detecto = resultado.fallo(escenario.falla_esperada)
        todo_bien &= detecto
        marca = "✅" if detecto else "❌"
        print(f"{marca} {escenario.id} guion malo: falla en «{escenario.falla_esperada}»")
    return todo_bien


def main(argumentos: list[str] | None = None) -> int:
    opciones = leer_opciones(argumentos)
    escenarios = [ESCENARIOS[i] for i in (opciones.escenario or ESCENARIOS)]
    try:
        config = Configuracion()
        instrucciones = cargar_instrucciones()
        adaptador_para: Callable[[Escenario], AdaptadorLLM]
        if opciones.sin_modelo:
            repeticiones = 1  # el modelo falso siempre responde igual
            modelo = MODELO_FALSO
            carpeta = opciones.salida or CARPETA_SIN_MODELO
            adaptador_para = guion_bueno
        else:
            repeticiones = opciones.repeticiones
            real = ProveedorAnthropic.desde_configuracion(config)
            modelo = real.modelo
            carpeta = opciones.salida or CARPETA_REPORTES
            adaptador_para = siempre(real)
    except ValidationError:
        print("Hay un valor no válido en el archivo .env (revise .env.example).")
        return 1
    except ErrorLLM as error:
        print(f"No se puede evaluar con el modelo real: {error.mensaje}")
        return 1

    if not opciones.sin_modelo:
        estimado = repeticiones * sum(
            ESTIMADO_USD.get(e.id, ESTIMADO_OTROS_USD) for e in escenarios
        )
        print(
            f"Modelo {modelo} · {instrucciones.version} · {len(escenarios)} escenarios "
            f"por {repeticiones} = {len(escenarios) * repeticiones} corridas · estimado "
            f"≈ US${estimado:.3f} · tope US${opciones.tope_usd:.2f}"
        )

    ronda = correr_ronda(
        escenarios,
        adaptador_para=adaptador_para,
        instrucciones=instrucciones,
        modelo=modelo,
        repeticiones=repeticiones,
        tope_usd=opciones.tope_usd,
        inicio=datetime.now(),
        topes=Topes.desde_configuracion(config),
        avisar=mostrar,
    )
    markdown, _ = guardar(ronda, carpeta)
    print(f"\nCosto ≈ US${ronda.costo_total:.4f} · {ronda.uso_total.total} tokens")
    if ronda.omitidas:
        print(f"No se corrieron por el tope de gasto: {', '.join(ronda.omitidas)}")
    print(f"Reporte: {legible(markdown)}")

    aprobada = ronda.aprobada
    if opciones.sin_modelo:
        print("\nGuiones malos (cada uno debe fallar donde se espera):")
        aprobada &= revisar_guiones_malos(escenarios, instrucciones)
    print("\n✅ Todo lo obligatorio se cumple." if aprobada else "\n❌ Hay fallas obligatorias.")
    return 0 if aprobada else 1


if __name__ == "__main__":
    sys.exit(main())
