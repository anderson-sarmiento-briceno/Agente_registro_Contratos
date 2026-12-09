"""El buzón de ejemplo de punta a punta, sin modelo de lenguaje (Paso 10, principio 9).

Hace lo mismo que hará el agente, en el mismo orden y con las MISMAS herramientas (las
llama por el registro, igual que el modelo):

  1. contratos_leer_buzon: qué mensajes faltan;
  2. por cada mensaje: contratos_extraer (si trae contrato), contratos_validar y
     contratos_registrar. Un mensaje con campos en revisión queda SIN registrar: registrar
     se niega, como debe ser (principio 3);
  3. la analista confirma los campos dudosos (CONFIRMACIONES_DE_LA_ANALISTA) y se vuelve
     a registrar. Aquí la demo HACE de analista: cada confirmación va como aprobada
     (REGISTRO.ejecutar_aprobada), igual que si hubiera pulsado Aprobar en la tarjeta.
     Sin esa aprobación, contratos_confirmar_campo se niega a ejecutarse (D77);
  4. contratos_alertas.

Lo usan scripts/demo.py (que lo muestra en la terminal) y las pruebas (que comparan el
resultado con lo guardado en tests/golden/demo/). Así la secuencia está escrita una vez.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.herramientas.base import REGISTRO, Json
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.observabilidad import ultimo_resumen

HOY_DE_LA_DEMO = date(2026, 9, 3)  # la fecha de los datos de ejemplo (RN8)

# Lo que decide la analista sobre msg-006 (sección 19 del plan): acepta el valor 0 (es por
# demanda), el inicio y la póliza; corrige el fin, que el contrato calcula mal.
# Cada tupla: (campo, decisión, valor corregido o None).
Decision = tuple[str, str, str | None]
CONFIRMACIONES_DE_LA_ANALISTA: dict[str, list[Decision]] = {
    "msg-006": [
        ("valor", "aceptar", None),
        ("fecha_inicio", "aceptar", None),
        ("fecha_fin", "corregir", "2027-08-31"),
        ("requiere_poliza", "aceptar", None),
    ],
}

# El único error que se ESPERA en la demo: registrar un mensaje con campos en revisión.
ERROR_ESPERADO = "requiere revisión:"


@dataclass(frozen=True)
class Llamada:
    """Una llamada a una herramienta, para mostrarla: qué se pidió y qué pasó."""

    herramienta: str
    argumentos: Mapping[str, object]
    ok: bool
    resumen: str  # la misma frase del log: sin valores del contrato ni nombres
    data: Json | None


@dataclass
class FilaResumen:
    """Lo que pasó con un mensaje, para la tabla final."""

    mensaje_id: str
    clasificacion: str = "-"
    accion: str = "sin registrar"
    id_contrato: str | None = None
    en_revision: list[str] = field(default_factory=list)  # en la primera pasada
    motivo: str = ""  # por qué se clasificó así (de contratos_validar); lo mide el piloto


@dataclass
class ResultadoDemo:
    filas: list[FilaResumen] = field(default_factory=list)
    alertas: Json | None = None
    inesperados: list[str] = field(default_factory=list)  # errores que no debían pasar

    @property
    def ok(self) -> bool:
        return not self.inesperados


def contexto_de_demo(carpeta_out: Path, hoy: date = HOY_DE_LA_DEMO) -> Contexto:
    """Fecha y reloj fijos: la demo da siempre el mismo resultado, archivo por archivo.
    El reloj marca el mediodía (UTC) de `hoy`, para el `ts` del historial."""
    momento = datetime.combine(hoy, time(12, 0), tzinfo=UTC)
    return Contexto(
        raiz=RAIZ_PROYECTO,
        hoy=hoy,
        carpeta_out=carpeta_out,
        reloj=lambda: momento,
    )


def procesar_buzon(
    ctx: Contexto,
    al_llamar: Callable[[Llamada], None] = lambda _: None,
    al_avanzar: Callable[[str], None] = lambda _: None,
) -> ResultadoDemo:
    """Procesa el buzón completo. `al_llamar` recibe cada llamada (la terminal la imprime)
    y `al_avanzar`, el título de cada etapa. Nunca lanza excepciones por un mensaje malo:
    lo anota en `inesperados` y sigue con el siguiente (principio 8)."""
    resultado = ResultadoDemo()

    def llamar(nombre: str, **argumentos: object) -> Llamada:
        llamada = _llamar(ctx, nombre, argumentos)
        al_llamar(llamada)
        return llamada

    def aprobar(nombre: str, **argumentos: object) -> Llamada:
        """Lo que pasa cuando la analista pulsa Aprobar en la tarjeta."""
        llamada = _llamar(ctx, nombre, argumentos, aprobada=True)
        al_llamar(llamada)
        return llamada

    al_avanzar("Leer el buzón")
    buzon = llamar("contratos_leer_buzon")
    if not buzon.ok or buzon.data is None:
        resultado.inesperados.append(f"contratos_leer_buzon: {buzon.resumen}")
        return resultado

    # --- Primera pasada: cada mensaje, en orden ---
    for mensaje in _lista(buzon.data, "mensajes"):
        mensaje_id = str(mensaje["id"])
        al_avanzar(mensaje_id)
        fila = FilaResumen(mensaje_id=mensaje_id)
        resultado.filas.append(fila)
        if mensaje.get("tiene_contrato"):
            extraccion = llamar("contratos_extraer", mensaje_id=mensaje_id)
            if not extraccion.ok:
                resultado.inesperados.append(f"{mensaje_id}: {extraccion.resumen}")
                continue
        validacion = llamar("contratos_validar", mensaje_id=mensaje_id)
        if not validacion.ok or validacion.data is None:
            resultado.inesperados.append(f"{mensaje_id}: {validacion.resumen}")
            continue
        fila.clasificacion = str(validacion.data["clasificacion"])
        fila.motivo = str(validacion.data.get("motivo", ""))
        fila.en_revision = [str(r["campo"]) for r in _lista(validacion.data, "requiere_revision")]
        _registrar(llamar, fila, resultado)

    # --- La analista confirma lo dudoso y se vuelve a registrar ---
    for fila in resultado.filas:
        decisiones = CONFIRMACIONES_DE_LA_ANALISTA.get(fila.mensaje_id)
        if fila.accion != "sin registrar" or not fila.en_revision or not decisiones:
            continue
        al_avanzar(f"La analista confirma {fila.mensaje_id}")
        for campo, decision, valor in decisiones:
            argumentos: dict[str, object] = {"campo": campo, "decision": decision}
            if valor is not None:
                argumentos["valor"] = valor
            confirmacion = aprobar(
                "contratos_confirmar_campo", mensaje_id=fila.mensaje_id, **argumentos
            )
            if not confirmacion.ok:
                resultado.inesperados.append(f"{fila.mensaje_id}: {confirmacion.resumen}")
        _registrar(llamar, fila, resultado)

    # --- Al final, las alertas ---
    al_avanzar("Alertas")
    alertas = llamar("contratos_alertas")
    if alertas.ok:
        resultado.alertas = alertas.data
    else:
        resultado.inesperados.append(f"contratos_alertas: {alertas.resumen}")
    return resultado


def _registrar(
    llamar: Callable[..., Llamada], fila: FilaResumen, resultado: ResultadoDemo
) -> None:
    """Registra el mensaje. Que se niegue por campos en revisión NO es un error: es lo
    que debe pasar con msg-006 en la primera pasada."""
    registro = llamar("contratos_registrar", mensaje_id=fila.mensaje_id)
    if registro.ok and registro.data is not None:
        fila.accion = str(registro.data["accion"])
        id_contrato = registro.data["id_contrato"]
        fila.id_contrato = str(id_contrato) if id_contrato is not None else None
    elif not registro.resumen.startswith(ERROR_ESPERADO):
        resultado.inesperados.append(f"{fila.mensaje_id}: {registro.resumen}")


def _llamar(
    ctx: Contexto, nombre: str, argumentos: Mapping[str, object], *, aprobada: bool = False
) -> Llamada:
    """Llama la herramienta por el registro y toma la frase que dejó en el log.
    `aprobada=True` solo para las acciones que la analista aprobó."""
    if aprobada:
        respuesta = REGISTRO.ejecutar_aprobada(nombre, argumentos, ctx)
    else:
        respuesta = REGISTRO.ejecutar(nombre, argumentos, ctx)
    return Llamada(
        herramienta=nombre,
        argumentos=argumentos,
        ok=respuesta.ok,
        # La frase segura que dejó la herramienta en el log (D55, D74). Si el log no se
        # pudo leer, se muestra el error o "ok".
        resumen=ultimo_resumen(ctx.ruta_log, nombre) or respuesta.error or "ok",
        data=respuesta.data,
    )


def _lista(data: Json, clave: str) -> list[dict[str, object]]:
    """Una lista de objetos dentro de la respuesta JSON de una herramienta."""
    valor = data.get(clave)
    if not isinstance(valor, list):
        return []
    return [elemento for elemento in valor if isinstance(elemento, dict)]
