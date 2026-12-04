"""Logs del programa y protección de datos personales.

Cada llamada a una herramienta deja una línea en out/log.jsonl (RN7):
    {"evento": "llamada_herramienta", "herramienta": ..., "sesion_id": ..., "mensaje_id": ...,
     "ok": ..., "resumen": ..., "ts": "2026-09-03T14:05:00Z"}
Desde el Paso 13, cada llamada al modelo también (solo modelo, tokens y motivo de fin):
    {"evento": "llamada_modelo", "modelo": ..., "tokens_entrada": ..., ...}

Por qué structlog: arma cada línea con una cadena de "procesadores" (agregar la hora,
enmascarar datos personales, convertir a JSON). Así ningún texto llega al archivo sin
pasar antes por el enmascarado, y la misma cadena se reutilizará en los logs del servidor.

Datos personales: el log NO debe guardar nombres de personas (por ejemplo, los
representantes legales) ni correos completos. Antes de escribir se reemplazan.
"""

import json
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

# Algo con forma de correo: usuario@dominio.ext
PATRON_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
LARGO_MAXIMO_RESUMEN = 300  # un resumen de log es corto; si no, se recorta
MARCA_PERSONA = "[persona]"


def enmascarar(texto: str, nombres_sensibles: Iterable[str] = ()) -> str:
    """Quita los datos personales de un texto:
    - cada nombre sensible (sin importar mayúsculas) se cambia por "[persona]",
    - cada correo se cambia por su primera letra y el dominio: "l***@periferia-ficticia.com".
    Los nombres largos se reemplazan primero, para que "Ana María Ruiz" no quede a medias
    si también está "Ana María"."""
    nombres = {n.strip() for n in nombres_sensibles if n.strip()}
    for nombre in sorted(nombres, key=len, reverse=True):
        texto = re.sub(re.escape(nombre), MARCA_PERSONA, texto, flags=re.IGNORECASE)
    return PATRON_EMAIL.sub(lambda m: f"{m.group(0)[0]}***@{m.group(1)}", texto)


class EnmascararDatosPersonales:
    """Procesador de structlog: enmascara todos los textos del evento antes de escribirlo."""

    def __init__(self, nombres_sensibles: Iterable[str]) -> None:
        self._nombres = tuple(nombres_sensibles)

    def __call__(self, logger: WrappedLogger, metodo: str, evento: EventDict) -> EventDict:
        for clave, valor in evento.items():
            if isinstance(valor, str):
                evento[clave] = enmascarar(valor, self._nombres)
        return evento


def _procesadores(nombres_sensibles: Iterable[str]) -> list[Processor]:
    """La cadena por la que pasa cada línea del log, en orden."""
    return [
        structlog.processors.EventRenamer("evento"),  # la clave "event" pasa a "evento"
        EnmascararDatosPersonales(nombres_sensibles),
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
        structlog.processors.JSONRenderer(ensure_ascii=False),  # deja las tildes legibles
    ]


def registrar_llamada(
    ruta_log: Path,
    *,
    herramienta: str,
    sesion_id: str | None,
    mensaje_id: str | None,
    ok: bool,
    resumen: str,
    nombres_sensibles: Iterable[str] = (),
) -> None:
    """Agrega una línea a out/log.jsonl con una llamada a herramienta.

    Nunca lanza excepciones: si el log no se puede escribir (disco lleno, permisos),
    avisa por la consola de errores y el programa sigue. Un fallo del log no debe
    hacer fallar la herramienta que se estaba registrando."""
    if len(resumen) > LARGO_MAXIMO_RESUMEN:
        resumen = resumen[: LARGO_MAXIMO_RESUMEN - 1] + "…"
    _escribir(
        ruta_log,
        "llamada_herramienta",
        nombres_sensibles,
        herramienta=herramienta,
        sesion_id=sesion_id,
        mensaje_id=mensaje_id,
        ok=ok,
        resumen=resumen,
    )


def registrar_llamada_modelo(
    ruta_log: Path,
    *,
    sesion_id: str | None,
    modelo: str,
    instrucciones: str,
    motivo_fin: str,
    entrada: int,
    salida: int,
    cache_leida: int,
    cache_escrita: int,
) -> None:
    """Agrega una línea a out/log.jsonl con una llamada al modelo (D73, Paso 13).

    Solo números y nombres técnicos: NUNCA el texto de la conversación (podría traer datos
    del contrato). Sirve para controlar el costo (Paso 19) y para saber con qué versión de
    las instrucciones ("prompt v1 · conocimiento v1 · reglas v1") pasó cada cosa."""
    _escribir(
        ruta_log,
        "llamada_modelo",
        (),
        sesion_id=sesion_id,
        modelo=modelo,
        instrucciones=instrucciones,
        motivo_fin=motivo_fin,
        tokens_entrada=entrada,
        tokens_salida=salida,
        tokens_cache_leida=cache_leida,
        tokens_cache_escrita=cache_escrita,
    )


def registrar_guardarrail(
    ruta_log: Path,
    *,
    sesion_id: str | None,
    regla: str,
    cantidades: Mapping[str, int],
    herramienta: str | None = None,
) -> None:
    """Agrega una línea a out/log.jsonl cuando actúa un guardarraíl (D88, Paso 15).

    `regla` es "valores_no_verificados" (se ocultó algo de la respuesta del modelo) o
    "posible_orden" (un resultado trae texto que parece una orden). Solo CUÁNTOS y de qué
    tipo: nunca el valor ni la frase, que podrían ser datos del contrato o del correo."""
    _escribir(
        ruta_log,
        "guardarrail",
        (),
        sesion_id=sesion_id,
        regla=regla,
        herramienta=herramienta,
        cantidades=dict(cantidades),
    )


def ultimo_resumen(ruta_log: Path, herramienta: str) -> str | None:
    """El resumen de la última línea del log, si es de esa herramienta (D74).

    Es la frase segura que escribió la herramienta (sin valores del contrato ni nombres):
    la demo y el chat la muestran tal cual, así se ve lo mismo que queda registrado.
    None si el log no existe o la última línea es de otra cosa."""
    try:
        lineas = ruta_log.read_text(encoding="utf-8").splitlines()
        ultima = json.loads(lineas[-1])
    except (OSError, IndexError, json.JSONDecodeError):
        return None
    if not isinstance(ultima, dict) or ultima.get("herramienta") != herramienta:
        return None
    resumen = ultima.get("resumen")
    return resumen if isinstance(resumen, str) else None


def _escribir(
    ruta_log: Path, evento: str, nombres_sensibles: Iterable[str], **campos: object
) -> None:
    """Escribe una línea en el log. Nunca lanza excepciones: si el log no se puede escribir
    (disco lleno, permisos), avisa por la consola de errores y el programa sigue."""
    try:
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n": cada línea termina igual en Windows y en Linux.
        with ruta_log.open("a", encoding="utf-8", newline="\n") as archivo:
            logger = structlog.BoundLogger(
                structlog.WriteLogger(archivo),
                processors=_procesadores(nombres_sensibles),
                context={},
            )
            logger.info(evento, **campos)
    except OSError as error:
        sys.stderr.write(f"aviso: no se pudo escribir el log {ruta_log.name}: {error.strerror}\n")
