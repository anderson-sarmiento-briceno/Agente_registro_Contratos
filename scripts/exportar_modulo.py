"""Genera modulo/ (agent.md, SKILL.md y LEEME.md) desde el prompt, el conocimiento, las
reglas y el registro de herramientas (Paso 21, D137).

    uv run python scripts/exportar_modulo.py            # escribe modulo/
    uv run python scripts/exportar_modulo.py --revisar  # solo revisa: código 1 si está viejo

Después de exportar, regenere los HTML (scripts/regenerar_html.py) para modulo/LEEME.html.
"""

import argparse
import sys

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.reutilizable.modulo import (
    archivos_del_modulo,
    desactualizados,
    escribir_modulo,
)


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Exporta el módulo reutilizable.")
    lector.add_argument(
        "--revisar", action="store_true", help="no escribe: dice si modulo/ está al día"
    )
    opciones = lector.parse_args(argumentos)

    archivos = archivos_del_modulo(RAIZ_PROYECTO)
    if opciones.revisar:
        viejos = desactualizados(RAIZ_PROYECTO, archivos)
        if viejos:
            print("modulo/ no está al día con sus fuentes:")
            for relativa in viejos:
                print(f"  - modulo/{relativa}")
            print("Corra: uv run python scripts/exportar_modulo.py")
            return 1
        print("modulo/ está al día.")
        return 0

    for ruta in escribir_modulo(RAIZ_PROYECTO, archivos):
        print(f"  ok {ruta.relative_to(RAIZ_PROYECTO).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
