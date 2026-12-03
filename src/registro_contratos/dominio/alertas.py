"""El reporte de alertas del maestro (HU-6): qué contratos o pólizas necesitan atención.

Cinco secciones, cada una con su regla:
  1. Vencen pronto: la fecha de fin está entre hoy y hoy + N días (N en reglas.yaml, 60).
  2. Pólizas pendientes: el contrato requiere póliza y su estado no es "vigente".
  3. Registrados desde el corte: fecha_registro igual o posterior a la fecha de corte
     (reglas.yaml, 2026-05-30): el periodo que se está poniendo al día.
  4. Ya vencidos: la fecha de fin ya pasó y el contrato sigue en el maestro.
  5. Sin comercial: la fila no tiene comercial asignado (RN10).
Un contrato puede salir en varias secciones, porque son riesgos distintos (Paso 9).

Los cálculos son código (calcular_alertas); el texto del reporte vive en una plantilla
Jinja2 (plantillas/alertas.md.j2), para cambiar la redacción sin tocar el código.
"""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, ConfigDict

from registro_contratos.dominio.modelos import EstadoPoliza, FilaMaestro, TipoPoliza
from registro_contratos.dominio.reglas import Reglas

CARPETA_PLANTILLAS = Path(__file__).resolve().parent.parent / "plantillas"
PLANTILLA_ALERTAS = "alertas.md.j2"
ARCHIVO_ALERTAS = "alertas.md"


class ContratoEnAlerta(BaseModel):
    """Un contrato tal como aparece en el reporte: solo lo necesario para actuar."""

    model_config = ConfigDict(frozen=True)

    id_contrato: str
    cliente: str
    fecha_fin: date
    # Días hasta el fin (positivo) o desde que venció (negativo). Hoy mismo es 0.
    dias_para_vencer: int
    requiere_poliza: bool
    tipo_poliza: list[TipoPoliza]
    estado_poliza: EstadoPoliza
    comercial: str  # vacío si no tiene (RN10)
    fecha_registro: date


class Alertas(BaseModel):
    """Todas las secciones del reporte, ya calculadas."""

    model_config = ConfigDict(frozen=True)

    hoy: date
    dias_alerta: int
    fecha_corte: date
    total_contratos: int
    vencen: list[ContratoEnAlerta]
    polizas_pendientes: list[ContratoEnAlerta]
    registrados_desde_corte: list[ContratoEnAlerta]
    vencidos: list[ContratoEnAlerta]
    sin_comercial: list[ContratoEnAlerta]


def calcular_alertas(maestro: Sequence[FilaMaestro], hoy: date, reglas: Reglas) -> Alertas:
    """Aplica las cinco reglas al maestro. `hoy` se inyecta (RN8): nunca se lee el reloj."""
    contratos = [_en_alerta(fila, hoy) for fila in maestro]
    limite = reglas.dias_alerta_vencimiento
    por_fin = sorted(contratos, key=lambda c: (c.fecha_fin, c.id_contrato))
    return Alertas(
        hoy=hoy,
        dias_alerta=limite,
        fecha_corte=reglas.fecha_corte,
        total_contratos=len(contratos),
        vencen=[c for c in por_fin if 0 <= c.dias_para_vencer <= limite],
        polizas_pendientes=[
            c for c in por_fin if c.requiere_poliza and c.estado_poliza != "vigente"
        ],
        registrados_desde_corte=sorted(
            (c for c in contratos if c.fecha_registro >= reglas.fecha_corte),
            key=lambda c: (c.fecha_registro, c.id_contrato),
        ),
        vencidos=[c for c in por_fin if c.dias_para_vencer < 0],
        sin_comercial=[c for c in por_fin if not c.comercial],
    )


def _en_alerta(fila: FilaMaestro, hoy: date) -> ContratoEnAlerta:
    return ContratoEnAlerta(
        id_contrato=fila.id_contrato,
        cliente=fila.cliente,
        fecha_fin=fila.fecha_fin,
        dias_para_vencer=(fila.fecha_fin - hoy).days,
        requiere_poliza=fila.requiere_poliza,
        tipo_poliza=fila.tipo_poliza,
        estado_poliza=fila.estado_poliza,
        comercial=fila.comercial,
        fecha_registro=fila.fecha_registro,
    )


# --- El texto del reporte -----------------------------------------------------------
def generar_reporte(alertas: Alertas) -> str:
    """El Markdown de out/alertas.md, a partir de la plantilla."""
    return _entorno().get_template(PLANTILLA_ALERTAS).render(a=alertas)


def _entorno() -> Environment:
    """La configuración de Jinja2:
    - StrictUndefined: si la plantilla usa un dato que no existe, falla (no deja un hueco);
    - trim_blocks/lstrip_blocks: las líneas de {% ... %} no dejan líneas en blanco;
    - sin autoescape: es Markdown, no HTML. Por eso el filtro `celda` protege las tablas."""
    entorno = Environment(
        loader=FileSystemLoader(CARPETA_PLANTILLAS),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        autoescape=False,
    )
    entorno.filters["celda"] = celda
    entorno.filters["dias"] = dias
    return entorno


def celda(valor: object) -> str:
    """Un texto seguro dentro de una tabla Markdown: un "|" en el nombre del cliente
    partiría la tabla, y un salto de línea la cortaría. Vacío se muestra como "—"."""
    texto = " ".join(str(valor).split()).replace("|", "\\|")
    return texto or "—"


def dias(cantidad: int) -> str:
    """ "1 día", "27 días", con la cantidad sin signo."""
    cantidad = abs(cantidad)
    return f"{cantidad} día" if cantidad == 1 else f"{cantidad} días"
