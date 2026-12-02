"""Valida los insumos de datos/ (buzón, maestro y comerciales) y las reglas de
config/reglas.yaml, sin modificar nada.

Separa dos niveles:
- ERRORES: el dato está roto (por ejemplo, un id_contrato repetido o un adjunto que no
  existe). El script termina con código 1 y el CI falla.
- SUGERENCIAS: el dato funciona pero se puede mejorar (por ejemplo, un comercial del
  maestro que no está en comerciales.json). Son para el dueño del dato; el CI no falla.

Uso:  uv run python scripts/validar_datos.py
"""

import sys
from pathlib import Path

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.lectura import Problema, validar_insumos


def _imprimir(titulo: str, problemas: list[Problema], vacio: str) -> None:
    print(f"\n{titulo} ({len(problemas)})")
    if not problemas:
        print(f"  {vacio}")
    for problema in problemas:
        print(f"  - {problema.archivo}: {problema.mensaje}")


def main(raiz: Path = RAIZ_PROYECTO) -> int:
    """Imprime el reporte. Devuelve 1 si hay errores y 0 si no (las sugerencias no fallan)."""
    resumen = validar_insumos(raiz)
    print("Validación de datos/ y config/reglas.yaml")
    print(
        f"  Buzón: {resumen.correos} mensajes · Maestro: {resumen.filas_maestro} contratos · "
        f"Comerciales: {resumen.comerciales}"
    )
    _imprimir("Errores", resumen.errores, "ninguno")
    _imprimir("Sugerencias para el dueño del dato", resumen.sugerencias, "ninguna")

    if resumen.errores:
        cantidad = len(resumen.errores)
        print(f"\nResultado: FALLA, {cantidad} error(es). Corrija el dato en su origen.")
        return 1
    print("\nResultado: OK, 0 errores.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
