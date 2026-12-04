"""Chat con el agente en la terminal (Paso 13). Usa el modelo REAL: necesita la clave en
.env y gasta dinero en cada mensaje (procesar el buzón completo, unos centavos de dólar).

Después de cada respuesta muestra:
  - la tabla de herramientas que llamó el agente en ese turno, en orden, con ✓ (bien),
    ✗ (falló), ⏸ (espera aprobación) o ○ (no se ejecutó) y la frase del log;
  - la respuesta del agente;
  - los tokens y el costo aproximado del turno y de toda la sesión.

Hasta el Paso 14, `contratos_confirmar_campo` no se ejecuta: queda pendiente (⏸).

Uso:  uv run python scripts/chat.py
      uv run python scripts/chat.py --hoy 2026-09-03 --salida out/prueba
Para terminar, escriba «salir» (o Ctrl+Z y Enter en Windows).
"""

import argparse
import io
import json
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

from pydantic import ValidationError

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.ciclo import Agente, LlamadaRealizada, Topes, Turno
from registro_contratos.agente.instrucciones import InstruccionesInvalidas, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.costos import texto_costo
from registro_contratos.agente.llm.proveedor_anthropic import ProveedorAnthropic
from registro_contratos.agente.llm.tipos import ErrorLLM
from registro_contratos.agente.sesion import Sesion
from registro_contratos.config import RAIZ_PROYECTO, Configuracion
from registro_contratos.dominio.reglas import ReglasInvalidas
from registro_contratos.dominio.validacion import describir_error_validacion

PALABRAS_PARA_SALIR = {"salir", "exit", "quit"}
MARCAS = {"ok": "✓", "error": "✗", "pendiente": "⏸", "no_ejecutada": "○"}


def imprimir_llamadas(llamadas: list[LlamadaRealizada]) -> None:
    """La tabla de herramientas del turno, en el orden en que se llamaron."""
    if not llamadas:
        print("  (no usó herramientas)")
        return
    for numero, llamada in enumerate(llamadas, start=1):
        argumentos = json.dumps(dict(llamada.argumentos), ensure_ascii=False)
        print(f"  {numero:>2}. {MARCAS[llamada.estado]} {llamada.herramienta} {argumentos}")
        print(f"        {llamada.resumen}")


def imprimir_turno(turno: Turno, sesion: Sesion, modelo: str) -> None:
    print("\nHerramientas de este turno:")
    imprimir_llamadas(turno.llamadas)
    print(f"\nAgente:\n{turno.texto}")
    if turno.pendientes:
        print(
            f"\n(⏸ {len(turno.pendientes)} acción(es) esperan aprobación: el botón Aprobar "
            "llega en el Paso 14.)"
        )
    print(
        f"\n[turno: {turno.uso.total} tokens, {texto_costo(modelo, turno.uso)} · "
        f"sesión: {sesion.uso.total} tokens, {texto_costo(modelo, sesion.uso)}]"
    )


def _fecha(texto: str) -> date:
    try:
        return date.fromisoformat(texto)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"«{texto}» no es una fecha AAAA-MM-DD") from error


def carpeta_salida(raiz: Path, texto: str | None) -> Path:
    """La carpeta de trabajo: out/ o una carpeta dentro de out/ (nunca datos/ ni otra).
    Lanza ValueError si `texto` se sale de out/."""
    salida = (raiz / "out").resolve()
    if texto is None:
        return salida
    carpeta = (raiz / texto).resolve()
    if not carpeta.is_relative_to(salida):
        raise ValueError(f"«{texto}» no está dentro de out/")
    return carpeta


def main(
    argumentos: list[str] | None = None,
    adaptador: AdaptadorLLM | None = None,
    leer: Callable[[str], str] = input,
    raiz: Path = RAIZ_PROYECTO,
) -> int:
    """`adaptador`, `leer` y `raiz` solo los pasan las pruebas (un ModeloFalso, un guion de
    mensajes y una copia temporal del proyecto); si no se dan, se usa el modelo real, el
    teclado y el proyecto."""
    lector = argparse.ArgumentParser(description="Chat con el agente (modelo real).")
    lector.add_argument("--hoy", type=_fecha, default=None, help="fecha de la sesión AAAA-MM-DD")
    lector.add_argument(
        "--salida", default=None, help="carpeta de trabajo dentro de out/ (por defecto, out/)"
    )
    opciones = lector.parse_args(argumentos)
    try:
        carpeta = carpeta_salida(raiz, opciones.salida)
    except ValueError as error:
        print(f"No se puede usar esa carpeta: {error}")
        return 1

    try:
        config = Configuracion()
        if adaptador is None:
            adaptador = ProveedorAnthropic.desde_configuracion(config)
        instrucciones = cargar_instrucciones()
    except ValidationError as error:
        print("Hay un valor no válido en el archivo .env:")
        for detalle in describir_error_validacion(error):
            print(f"  - {detalle}")
        return 1
    except (InstruccionesInvalidas, ReglasInvalidas) as error:
        print(f"No se pudieron armar las instrucciones del agente: {error}")
        return 1
    except ErrorLLM as error:
        print(f"No se puede iniciar el chat: {error.mensaje}")
        return 1

    topes = Topes.desde_configuracion(config)
    agente = Agente(adaptador=adaptador, instrucciones=instrucciones, topes=topes)
    sesion = Sesion.nueva(hoy=opciones.hoy, raiz=raiz, carpeta_out=carpeta)
    print(
        f"Sesión {sesion.id} · hoy {sesion.hoy} · modelo {adaptador.modelo} · "
        f"{instrucciones.version}"
    )
    relativa = carpeta.relative_to(raiz.resolve()).as_posix()
    print(
        f"Trabaja en {relativa}/ · topes: {topes.iteraciones} pasos por turno, "
        f"{topes.tokens_sesion} tokens por sesión. Escriba «salir» para terminar."
    )

    while True:
        try:
            texto = leer("\nUsted: ").strip()
        except EOFError:
            break
        if not texto:
            continue
        if texto.lower() in PALABRAS_PARA_SALIR:
            break
        imprimir_turno(agente.responder(sesion, texto), sesion, adaptador.modelo)

    print(f"\nFin de la sesión {sesion.id}: {sesion.uso.total} tokens, "
          f"{texto_costo(adaptador.modelo, sesion.uso)}.")
    return 0


if __name__ == "__main__":
    # Que las tildes y los símbolos salgan bien también en la consola de Windows.
    for flujo in (sys.stdout, sys.stdin):
        if isinstance(flujo, io.TextIOWrapper):
            flujo.reconfigure(encoding="utf-8")
    sys.exit(main())
