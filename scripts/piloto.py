"""El piloto sin modelo (Paso 22): procesa el lote de piloto/buzon/ y mide O1 a O4.

Gratis: no usa la clave ni el modelo. Procesa los mensajes con las MISMAS herramientas y
en el mismo orden que la demostración, pero SIN confirmaciones de la analista: mide la
primera pasada. Luego compara con piloto/esperado.yaml (escrito antes de correr el lote).

Qué hace:
  - arma out/piloto/raiz/ desde cero: config/, el maestro y los comerciales de datos/ y
    el buzón del piloto (datos/ y piloto/ no se tocan);
  - procesa el lote y muestra cada llamada a una herramienta, en orden;
  - imprime la tabla por mensaje y O1 a O4, y la guarda en out/piloto/resultado.md.

El código de salida es 0 aunque el piloto encuentre fallas: encontrarlas es su trabajo.
Solo es 1 si el lote no se pudo procesar o una herramienta falló sin que se esperara.

Uso:  uv run python scripts/piloto.py
Para el chat con el modelo real sobre el mismo lote:  uv run python scripts/chat.py --piloto
"""

import io
import sys

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import Llamada, contexto_de_demo, procesar_buzon
from registro_contratos.herramientas.contexto import CARPETA_SALIDA, Contexto
from registro_contratos.piloto import (
    CARPETA_TRABAJO,
    cargar_esperado,
    medir,
    preparar_raiz,
    reporte_md,
)


def _imprimir_llamada(llamada: Llamada) -> None:
    argumentos = ", ".join(f"{clave}={valor}" for clave, valor in llamada.argumentos.items())
    print(f"  → {llamada.herramienta}({argumentos})")
    print(f"      {'✓' if llamada.ok else '✗'} {llamada.resumen}")


def main() -> int:
    esperado = cargar_esperado()
    trabajo = RAIZ_PROYECTO / CARPETA_SALIDA / CARPETA_TRABAJO
    raiz = preparar_raiz(trabajo / "raiz")
    # Misma fecha y reloj fijos que la demo: el piloto da siempre el mismo resultado.
    base = contexto_de_demo(raiz / CARPETA_SALIDA, esperado.hoy)
    ctx = Contexto(raiz=raiz, hoy=esperado.hoy, carpeta_out=raiz / CARPETA_SALIDA, reloj=base.reloj)

    print(f"Piloto sin modelo · hoy = {esperado.hoy} · {len(esperado.mensajes)} mensajes")
    print("Trabaja en out/piloto/raiz/ (sin confirmaciones: mide la primera pasada)")
    resultado = procesar_buzon(
        ctx, al_llamar=_imprimir_llamada, al_avanzar=lambda titulo: print(f"\n{titulo}")
    )
    medicion = medir(ctx, resultado, esperado)
    reporte = reporte_md(medicion)
    (trabajo / "resultado.md").write_text(reporte, encoding="utf-8")
    print("\n" + reporte)
    print("Guardado en out/piloto/resultado.md")
    return 1 if medicion.inesperados else 0


if __name__ == "__main__":
    # Que las tildes, las flechas y las marcas salgan bien en la consola de Windows.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
