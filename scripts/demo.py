"""Demostración sin modelo de lenguaje: procesa los 6 mensajes del buzón de ejemplo con
las mismas herramientas que usará el agente, y muestra cada llamada en orden (Paso 10).

No necesita la clave de la API ni gasta dinero: todo es código determinista. Si esto no
funciona, el agente tampoco (sugerencia S2).

Qué hace:
  - limpia y usa SOLO out/demo/ (nunca el resto de out/, donde queda el trabajo real);
  - procesa los mensajes con la fecha fija 2026-09-03 (o la de --hoy);
  - msg-006 queda sin registrar en la primera pasada; luego la analista confirma sus
    campos y se registra;
  - termina con una tabla por mensaje y el resumen de las alertas.
Termina con código 1 si alguna herramienta falló sin que se esperara (así falla el CI).

Uso:  uv run python scripts/demo.py
      uv run python scripts/demo.py --hoy 2026-10-01
"""

import argparse
import io
import shutil
import sys
from datetime import date
from pathlib import Path

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import (
    HOY_DE_LA_DEMO,
    FilaResumen,
    Llamada,
    contexto_de_demo,
    procesar_buzon,
)

CARPETA_DEMO = RAIZ_PROYECTO / "out" / "demo"


def _imprimir_llamada(llamada: Llamada) -> None:
    """ "→ contratos_extraer(mensaje_id=msg-001)" y debajo el resultado, con ✓ o ✗."""
    argumentos = ", ".join(f"{clave}={valor}" for clave, valor in llamada.argumentos.items())
    marca = "✓" if llamada.ok else "✗"
    print(f"  → {llamada.herramienta}({argumentos})")
    print(f"      {marca} {llamada.resumen}")


def _imprimir_etapa(titulo: str) -> None:
    print(f"\n{titulo}")


def _imprimir_tabla(filas: list[FilaResumen]) -> None:
    """Una tabla de texto con ancho fijo, que se lee bien en cualquier terminal."""
    encabezado = ("Mensaje", "Clasificación", "Acción", "Contrato", "En revisión (1.ª pasada)")
    datos = [
        (
            f.mensaje_id,
            f.clasificacion,
            f.accion,
            f.id_contrato or "-",
            ", ".join(f.en_revision) or "-",
        )
        for f in filas
    ]
    anchos = [max(len(fila[i]) for fila in [encabezado, *datos]) for i in range(len(encabezado))]
    for fila in [encabezado, tuple("-" * ancho for ancho in anchos), *datos]:
        celdas = (texto.ljust(ancho) for texto, ancho in zip(fila, anchos, strict=True))
        print(("  " + "  ".join(celdas)).rstrip())


def _limpiar(carpeta: Path) -> None:
    """Borra la carpeta de la demo. Por seguridad, solo si está dentro de out/."""
    salida = (RAIZ_PROYECTO / "out").resolve()
    if not carpeta.resolve().is_relative_to(salida):
        raise SystemExit(f"la carpeta {carpeta} no está dentro de out/: no se borra")
    shutil.rmtree(carpeta, ignore_errors=True)


def _fecha(texto: str) -> date:
    try:
        return date.fromisoformat(texto)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"«{texto}» no es una fecha AAAA-MM-DD") from error


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Demostración sin modelo de lenguaje.")
    lector.add_argument(
        "--hoy", type=_fecha, default=HOY_DE_LA_DEMO, help="fecha de referencia AAAA-MM-DD"
    )
    opciones = lector.parse_args(argumentos)

    _limpiar(CARPETA_DEMO)
    print(f"Demostración sin modelo · hoy = {opciones.hoy} · salida en out/demo/")
    ctx = contexto_de_demo(CARPETA_DEMO, opciones.hoy)
    resultado = procesar_buzon(ctx, al_llamar=_imprimir_llamada, al_avanzar=_imprimir_etapa)

    print("\nResumen por mensaje")
    _imprimir_tabla(resultado.filas)
    if resultado.alertas is not None:
        print("\nAlertas (detalle en out/demo/alertas.md)")
        alertas = resultado.alertas["alertas"]
        if isinstance(alertas, dict):
            for clave, titulo in (
                ("vencen", f"Vencen en {alertas['dias_alerta']} días o menos"),
                ("polizas_pendientes", "Pólizas pendientes"),
                ("registrados_desde_corte", f"Registrados desde el {alertas['fecha_corte']}"),
                ("vencidos", "Ya vencidos"),
                ("sin_comercial", "Sin comercial asignado"),
            ):
                contratos = alertas[clave]
                ids = [c["id_contrato"] for c in contratos] if isinstance(contratos, list) else []
                print(f"  {titulo}: {len(ids)}  {', '.join(ids)}")

    if not resultado.ok:
        print("\nResultado: FALLA. Errores que no se esperaban:")
        for error in resultado.inesperados:
            print(f"  - {error}")
        return 1
    print("\nResultado: OK.")
    return 0


if __name__ == "__main__":
    # Que las tildes y las flechas salgan bien también en la consola de Windows.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
