"""Servidor de DEMOSTRACIÓN de la página del chat (Paso 17, D106). No necesita clave ni
gasta dinero: responde un modelo de mentira con un guion fijo, el ejemplo de la sección 19
del plan. Sirve para revisar la pantalla: la tabla de herramientas, las tarjetas y los
botones Aprobar y Rechazar.

Las herramientas son las REALES: leen datos/ y escriben en out/demo-web/sesiones/<id>/, con
la fecha fija 2026-09-03. Lo único de mentira es quién decide qué herramienta llamar.

El guion (lo que "decide" el modelo, en orden):
  1. Primer mensaje (por ejemplo «Procesa el buzón…»): lee el buzón, procesa los 6 mensajes
     como la demo (extraer, validar, registrar; msg-006 queda en revisión), genera las
     alertas y responde con una tabla.
  2. Segundo mensaje (por ejemplo «confirmo el valor 0 y la fecha fin 2027-08-31»): pide
     confirmar los 4 campos de msg-006 → 4 tarjetas.
  3. Cuando se resuelve la última tarjeta: registra msg-006 y actualiza las alertas.
Responde lo mismo escriba lo que escriba; la página lo avisa con una franja.

Uso:  uv run python scripts/servidor_demo.py            → http://127.0.0.1:8000
      uv run python scripts/servidor_demo.py --puerto 8765
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from registro_contratos.agente.llm.falso import pide, pide_varias, responde
from registro_contratos.agente.llm.tipos import DefinicionHerramienta, Mensaje, Respuesta
from registro_contratos.api.app import crear_app
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import CONFIRMACIONES_DE_LA_ANALISTA, HOY_DE_LA_DEMO

MODELO_DEMO = "guion-de-demostracion"
CARPETA_DEMO = "demo-web"  # out/demo-web/sesiones/<id>/: aparte de las conversaciones reales


def _procesar(mensaje_id: str, *, registrar: bool = True, extraer: bool = True) -> Respuesta:
    """Un mensaje del buzón, como lo hace la demo: extraer (si trae contrato), validar y
    registrar, en una sola respuesta del modelo (se ejecutan en orden, D75)."""
    llamadas: list[tuple[str, dict[str, object]]] = []
    if extraer:
        llamadas.append(("contratos_extraer", {"mensaje_id": mensaje_id}))
    llamadas.append(("contratos_validar", {"mensaje_id": mensaje_id}))
    if registrar:
        llamadas.append(("contratos_registrar", {"mensaje_id": mensaje_id}))
    return pide_varias(llamadas)


RESUMEN_DEL_BUZON = """Procesé los 6 mensajes pendientes del buzón.

| Mensaje | Clasificación | Qué pasó |
|---|---|---|
| msg-001 | nuevo | registrado como **CT-2026-015** |
| msg-002 | nuevo | registrado como **CT-2026-016** |
| msg-003 | actualización | otrosí aplicado a **CT-2026-011** |
| msg-004 | duplicado | ya estaba como **CT-2026-012**: solo se marcó como procesado |
| msg-005 | rechazado | es una cotización, no un contrato |
| msg-006 | nuevo | **en revisión**: no se registró |

**msg-006 (CM-2026-03) necesita su decisión** en 4 campos:
- `valor`: el contrato es por demanda, sin valor fijo;
- `fecha_inicio`: se firmó "en el mes de agosto", sin día;
- `fecha_fin`: depende de la fecha de inicio;
- `requiere_poliza`: la póliza solo se exige para órdenes grandes.

El reporte de alertas quedó listo: puede bajarlo con «Descargar alertas».

¿Qué valores confirmo para msg-006?"""

TARJETAS_LISTAS = (
    "Preparé las 4 confirmaciones de msg-006. Revíselas abajo y apruebe o rechace cada una "
    "con los botones: no se escribe nada hasta que usted decida."
)
CIERRE = (
    "Pedí registrar msg-006 con lo que usted decidió; el resultado está en la tabla de "
    "herramientas. También actualicé el reporte de alertas."
)
FIN_DEL_GUION = (
    "La demostración terminó. Para verla otra vez, pulse «Nueva conversación»."
)


def _confirmaciones() -> list[tuple[str, dict[str, object]]]:
    """Las 4 confirmaciones de msg-006, las mismas de la demo sin modelo."""
    llamadas: list[tuple[str, dict[str, object]]] = []
    for campo, decision, valor in CONFIRMACIONES_DE_LA_ANALISTA["msg-006"]:
        argumentos: dict[str, object] = {
            "mensaje_id": "msg-006",
            "campo": campo,
            "decision": decision,
        }
        if valor is not None:
            argumentos["valor"] = valor
        llamadas.append(("contratos_confirmar_campo", argumentos))
    return llamadas


# Cada elemento es UNA respuesta del modelo, en orden.
GUION: list[Respuesta] = [
    # Turno 1: el buzón completo.
    pide("contratos_leer_buzon"),
    _procesar("msg-001"),
    _procesar("msg-002"),
    _procesar("msg-003"),
    _procesar("msg-004"),
    _procesar("msg-005", extraer=False),  # una cotización: no trae contrato que extraer
    _procesar("msg-006", registrar=False),  # en revisión: el agente no intenta registrarlo
    pide("contratos_alertas"),
    responde(RESUMEN_DEL_BUZON),
    # Turno 2: la analista dice qué confirma → 4 tarjetas.
    pide_varias(_confirmaciones()),
    responde(TARJETAS_LISTAS),
    # Turno 3: resueltas las tarjetas, registrar y actualizar las alertas.
    pide("contratos_registrar", {"mensaje_id": "msg-006"}),
    pide("contratos_alertas"),
    responde(CIERRE),
]


class GuionDeDemostracion:
    """Cumple AdaptadorLLM. Para saber en qué paso del guion va, cuenta cuántas respuestas
    del modelo hay ya en la conversación. Así cada conversación lleva su propio avance y no
    se guarda nada aparte."""

    @property
    def modelo(self) -> str:
        return MODELO_DEMO

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        paso = sum(1 for mensaje in mensajes if mensaje.rol == "asistente")
        return GUION[paso] if paso < len(GUION) else responde(FIN_DEL_GUION)


def armar_app(raiz: Path = RAIZ_PROYECTO) -> FastAPI:
    """La aplicación de demostración (la usan main y las pruebas)."""
    return crear_app(
        adaptador=GuionDeDemostracion(),
        raiz=raiz,
        hoy=lambda: HOY_DE_LA_DEMO,
        carpeta_sesiones=raiz / "out" / CARPETA_DEMO / "sesiones",
        demo=True,
    )


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Página del chat con un modelo de mentira.")
    lector.add_argument("--puerto", type=int, default=8000, help="por defecto, 8000")
    opciones = lector.parse_args(argumentos)
    print(f"Modo demostración (sin clave, sin gasto) en http://127.0.0.1:{opciones.puerto}")
    print("Escriba primero «Procesa el buzón…» y después «confirmo el valor 0 y la fecha fin")
    print("2027-08-31». Para terminar, Ctrl+C.")
    # Solo en este equipo (127.0.0.1): no se abre a la red.
    uvicorn.run(armar_app(), host="127.0.0.1", port=opciones.puerto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
