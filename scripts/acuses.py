"""Prepara el acuse para el comercial de cada mensaje del buzón (Paso 22, ajuste 4 de B13).

La regla de gobierno (punto 3) pide responderle al comercial: recibido, cómo se clasificó,
con qué número quedó y qué falta. Enviarlo necesita la integración con el correo (sección 14
del plan); mientras tanto, este script deja el texto listo en <salida>/acuses/<mensaje>.txt.

Gratis: no usa el modelo. Lee el buzón, procesados.json y la copia del maestro.

Uso:
    uv run python scripts/acuses.py               # lo que registró el chat (out/)
    uv run python scripts/acuses.py --demo        # lo que registró la demo (out/demo/)
    uv run python scripts/acuses.py --piloto      # el lote del piloto (después de piloto.py)
"""

import argparse
import io
import sys

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.acuses import CARPETA_ACUSES, generar_acuses
from registro_contratos.dominio.reglas import cargar_reglas, ruta_reglas
from registro_contratos.herramientas.contexto import CARPETA_SALIDA
from registro_contratos.piloto import CARPETA_TRABAJO


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Acuses para los comerciales (Paso 22).")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--demo", action="store_true", help="usar lo que dejó scripts/demo.py")
    grupo.add_argument("--piloto", action="store_true", help="usar lo que dejó scripts/piloto.py")
    opciones = parser.parse_args(argumentos)

    raiz = RAIZ_PROYECTO
    salida = RAIZ_PROYECTO / CARPETA_SALIDA
    if opciones.demo:
        salida = salida / "demo"
    elif opciones.piloto:
        raiz = salida / CARPETA_TRABAJO / "raiz"
        salida = raiz / CARPETA_SALIDA
        if not raiz.exists():
            print("Primero corra el piloto: uv run python scripts/piloto.py")
            return 1

    acuses = generar_acuses(raiz, salida, cargar_reglas(ruta_reglas(raiz)))
    for acuse in acuses:
        print(f"--- {acuse.mensaje_id} ---")
        print(acuse.texto)
    print(f"{len(acuses)} acuses en {(salida / CARPETA_ACUSES).relative_to(RAIZ_PROYECTO)}")
    return 0


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
