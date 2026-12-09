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

from registro_contratos.agente.llm.falso import responde
from registro_contratos.agente.llm.tipos import DefinicionHerramienta, Mensaje, Respuesta
from registro_contratos.api.app import crear_app
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import HOY_DE_LA_DEMO

# El guion vive en evaluacion/guiones.py (Paso 18): el mismo que usan las pruebas del
# evaluador, para no tenerlo escrito dos veces. Cada elemento es UNA respuesta del modelo.
from registro_contratos.evaluacion.guiones import FIN_DEL_GUION, GUION_SECCION_19

MODELO_DEMO = "guion-de-demostracion"
CARPETA_DEMO = "demo-web"  # out/demo-web/sesiones/<id>/: aparte de las conversaciones reales
GUION: list[Respuesta] = GUION_SECCION_19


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
        # Su propio costos.jsonl (Paso 19): el guion no debe contar como gasto real del día.
        ruta_costos=raiz / "out" / CARPETA_DEMO / "costos.jsonl",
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
