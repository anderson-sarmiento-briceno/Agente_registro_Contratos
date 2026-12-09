"""El costo de cada turno, en out/costos.jsonl (Paso 19, D120).

Una línea por turno del agente (un mensaje de la analista o un botón que llamó al modelo),
con lo necesario para saber cuánto cuesta el agente:

    {"ts": "2026-12-09T15:30:12+00:00", "dia": "2026-12-09", "sesion": "6106…",
     "origen": "web", "modelo": "claude-haiku-5-5", "instrucciones": "prompt v5 · …",
     "motivo": "respondio", "entrada": 5, "salida": 1500, "cache_leida": 90000,
     "cache_escrita": 0, "tokens": 91505, "costo_usd": 0.00165, "herramientas": 18,
     "mensajes_procesados": ["msg-001", "msg-002"]}

- Sin datos personales ni del contrato: ni la IP del visitante (D119), ni textos, ni valores.
  Los ids de los mensajes (msg-001) no identifican a nadie y sirven para el costo por
  mensaje procesado (scripts/costos.py, D121).
- "dia" es el día UTC, el mismo de los topes diarios de la API: así, al arrancar, el
  servidor suma el gasto de hoy desde este archivo y un reinicio no lo vuelve a cero.
- Si no se puede escribir, el turno sigue igual (se avisa en la consola): el costo es para
  medir, no debe tumbar la conversación.
"""

import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from registro_contratos.agente.llm.costos import costo_aproximado
from registro_contratos.agente.llm.tipos import Uso

ARCHIVO_COSTOS = "costos.jsonl"
REGISTRAR = "contratos_registrar"


@dataclass(frozen=True)
class LineaCosto:
    """Una línea de out/costos.jsonl ya leída (solo lo que usan los topes y costos.py)."""

    dia: date
    sesion: str
    origen: str
    tokens: int
    costo_usd: float | None
    mensajes_procesados: tuple[str, ...]


@dataclass(frozen=True)
class RegistroCostos:
    """Dónde y cómo se anota el costo de cada turno. El ciclo lo recibe ya armado: la web
    usa origen "web" y el chat de la terminal "chat". Las evaluaciones no lo usan, para no
    mezclar pruebas con el uso real."""

    ruta: Path
    origen: str
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC)

    def anotar(
        self,
        *,
        sesion_id: str,
        modelo: str,
        instrucciones: str,
        motivo: str,
        uso: Uso,
        herramientas: int,
        mensajes_procesados: Iterable[str],
    ) -> None:
        procesados = list(dict.fromkeys(mensajes_procesados))  # sin repetir, en orden
        if uso.total == 0 and not procesados:
            return  # un botón que no llamó al modelo ni registró nada: no hay costo
        momento = self.reloj().astimezone(UTC)
        linea = {
            "ts": momento.isoformat(timespec="seconds"),
            "dia": momento.date().isoformat(),
            "sesion": sesion_id,
            "origen": self.origen,
            "modelo": modelo,
            "instrucciones": instrucciones,
            "motivo": motivo,
            "entrada": uso.entrada,
            "salida": uso.salida,
            "cache_leida": uso.cache_leida,
            "cache_escrita": uso.cache_escrita,
            "tokens": uso.total,
            "costo_usd": costo_aproximado(modelo, uso),
            "herramientas": herramientas,
            "mensajes_procesados": procesados,
        }
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            with self.ruta.open("a", encoding="utf-8", newline="\n") as archivo:
                archivo.write(json.dumps(linea, ensure_ascii=False) + "\n")
        except OSError as error:
            sys.stderr.write(f"aviso: no se pudo escribir {self.ruta.name}: {error.strerror}\n")


def leer_costos(ruta: Path) -> list[LineaCosto]:
    """Las líneas de out/costos.jsonl. Una línea dañada se salta (se avisa en la consola):
    un archivo de medición no debe impedir que arranque el servidor."""
    if not ruta.exists():
        return []
    lineas: list[LineaCosto] = []
    for numero, texto in enumerate(ruta.read_text(encoding="utf-8").splitlines(), start=1):
        if not texto.strip():
            continue
        try:
            datos = json.loads(texto)
            costo = datos.get("costo_usd")
            lineas.append(
                LineaCosto(
                    dia=date.fromisoformat(datos["dia"]),
                    sesion=str(datos["sesion"]),
                    origen=str(datos.get("origen", "?")),
                    tokens=int(datos.get("tokens", 0)),
                    costo_usd=float(costo) if costo is not None else None,
                    mensajes_procesados=tuple(datos.get("mensajes_procesados", ())),
                )
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            sys.stderr.write(f"aviso: {ruta.name}, línea {numero} dañada; se salta\n")
    return lineas


def mensajes_procesados(llamadas: Iterable[tuple[str, object, str]]) -> list[str]:
    """Los mensajes que `contratos_registrar` cerró BIEN en el turno, a partir de
    (herramienta, mensaje_id, estado). Un registro que se negó (campos en revisión) no
    cuenta: ese mensaje todavía no está procesado."""
    return [
        mensaje_id
        for herramienta, mensaje_id, estado in llamadas
        if herramienta == REGISTRAR and estado == "ok" and isinstance(mensaje_id, str)
    ]
