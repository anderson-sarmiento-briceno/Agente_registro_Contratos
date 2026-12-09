"""Cuánto cuesta el agente (Paso 19, D121). Lee out/costos.jsonl y muestra, por día:
conversaciones, turnos, tokens, costo y COSTO POR MENSAJE PROCESADO. No gasta nada: solo lee.

Uso:
    uv run python scripts/costos.py                       # todo el archivo
    uv run python scripts/costos.py --desde 2026-12-01
    uv run python scripts/costos.py --origen web          # solo la web (o "chat")

"Mensaje procesado" es un mensaje del buzón que `contratos_registrar` cerró bien (nuevo,
actualización, duplicado o rechazado). El costo por mensaje es el costo del día dividido
entre esos mensajes: incluye también las preguntas y las confirmaciones de ese día, porque
son parte de procesar el buzón.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from registro_contratos.agente.registro_costos import ARCHIVO_COSTOS, LineaCosto, leer_costos
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.herramientas.contexto import CARPETA_SALIDA

RUTA_POR_DEFECTO = RAIZ_PROYECTO / CARPETA_SALIDA / ARCHIVO_COSTOS


@dataclass
class ResumenDia:
    sesiones: set[str] = field(default_factory=set)
    turnos: int = 0
    tokens: int = 0
    costo: float = 0.0
    sin_tarifa: int = 0  # turnos de un modelo sin tarifa conocida (no suman costo)
    procesados: int = 0

    def sumar(self, linea: LineaCosto) -> None:
        self.sesiones.add(linea.sesion)
        self.turnos += 1
        self.tokens += linea.tokens
        if linea.costo_usd is None:
            self.sin_tarifa += 1
        else:
            self.costo += linea.costo_usd
        self.procesados += len(linea.mensajes_procesados)

    @property
    def costo_por_mensaje(self) -> str:
        return f"US${self.costo / self.procesados:.5f}" if self.procesados else "-"


def resumir(lineas: Sequence[LineaCosto]) -> dict[date, ResumenDia]:
    """Las líneas agrupadas por día, en orden."""
    dias: dict[date, ResumenDia] = {}
    for linea in sorted(lineas, key=lambda linea: linea.dia):
        dias.setdefault(linea.dia, ResumenDia()).sumar(linea)
    return dias


def tabla(dias: dict[date, ResumenDia]) -> list[str]:
    """Las filas de texto: una por día y el total."""
    filas = [
        f"{'Día':<12}{'Conv.':>7}{'Turnos':>8}{'Tokens':>12}{'Costo':>12}"
        f"{'Procesados':>12}{'Por mensaje':>14}"
    ]
    total = ResumenDia()
    for dia, resumen in dias.items():
        filas.append(_fila(dia.isoformat(), resumen))
        total.sesiones |= resumen.sesiones
        total.turnos += resumen.turnos
        total.tokens += resumen.tokens
        total.costo += resumen.costo
        total.sin_tarifa += resumen.sin_tarifa
        total.procesados += resumen.procesados
    filas.append(_fila("Total", total))
    if total.sin_tarifa:
        filas.append(f"({total.sin_tarifa} turnos de un modelo sin tarifa conocida no suman costo)")
    return filas


def _fila(etiqueta: str, resumen: ResumenDia) -> str:
    return (
        f"{etiqueta:<12}{len(resumen.sesiones):>7}{resumen.turnos:>8}{resumen.tokens:>12}"
        f"{'US$' + format(resumen.costo, '.4f'):>12}{resumen.procesados:>12}"
        f"{resumen.costo_por_mensaje:>14}"
    )


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Costo del agente por día (out/costos.jsonl).")
    lector.add_argument("--desde", type=date.fromisoformat, help="desde este día, AAAA-MM-DD")
    lector.add_argument("--origen", choices=["web", "chat"], help="solo la web o solo el chat")
    lector.add_argument("--archivo", type=Path, default=RUTA_POR_DEFECTO, help=argparse.SUPPRESS)
    opciones = lector.parse_args(argumentos)
    # La consola de Windows no siempre usa UTF-8; así "Día" se ve bien.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    lineas = [
        linea
        for linea in leer_costos(opciones.archivo)
        if (opciones.desde is None or linea.dia >= opciones.desde)
        and (opciones.origen is None or linea.origen == opciones.origen)
    ]
    if not lineas:
        print("Todavía no hay costos registrados (out/costos.jsonl está vacío o no existe).")
        return 0
    print("\n".join(tabla(resumir(lineas))))
    print("\nEl costo es aproximado (tarifa pública); el exacto es el de la factura.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
