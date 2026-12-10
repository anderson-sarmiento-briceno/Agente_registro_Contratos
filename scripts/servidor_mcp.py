"""El servidor MCP local, por stdio (Paso 21, D135): todas las herramientas del agente para
otra aplicación de agentes (Claude Code, Claude Desktop…), sin pasar por nuestra página.

No se corre a mano: lo arranca la aplicación que se conecta, con la configuración que
explica modulo/LEEME.md. Por ejemplo, en Claude Code (archivo .mcp.json del proyecto):

    {"mcpServers": {"registro-contratos": {
        "command": "uv", "args": ["run", "python", "scripts/servidor_mcp.py"]}}}

Opciones (las mismas de scripts/chat.py):
    --hoy 2026-09-03      fecha de referencia (por defecto, la del equipo)
    --salida out/mcp      carpeta de trabajo dentro de out/ (por defecto, out/mcp/)
    --usuario laura       quién confirma los campos (por defecto, analista)

Importante: por stdio, la salida estándar ES el canal del protocolo. Este script no
imprime nada ahí; los avisos van a la salida de errores (stderr) y el log, a out/.
No usa el modelo de lenguaje ni la clave: el modelo lo pone la aplicación que se conecta.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

import anyio
from mcp.server.stdio import stdio_server

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.herramientas.contexto import CARPETA_SALIDA, Contexto
from registro_contratos.reutilizable.servidor_mcp import crear_servidor_mcp

CARPETA_MCP = "mcp"  # out/mcp/: no se mezcla con el chat ni con la demo


def _fecha(texto: str) -> date:
    try:
        return date.fromisoformat(texto)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"«{texto}» no es una fecha AAAA-MM-DD") from error


def carpeta_salida(raiz: Path, texto: str | None) -> Path:
    """La carpeta de trabajo: out/mcp/ o la que se pida, siempre dentro de out/.
    Lanza ValueError si `texto` se sale de out/."""
    salida = (raiz / CARPETA_SALIDA).resolve()
    if texto is None:
        return salida / CARPETA_MCP
    carpeta = (raiz / texto).resolve()
    if not carpeta.is_relative_to(salida):
        raise ValueError(f"«{texto}» no está dentro de out/")
    return carpeta


def armar_contexto(argumentos: list[str] | None = None, raiz: Path = RAIZ_PROYECTO) -> Contexto:
    """El lugar de trabajo de todas las llamadas, desde las opciones. Lanza ValueError si
    --salida se sale de out/. (Separado de main para probarlo sin arrancar el servidor.)"""
    lector = argparse.ArgumentParser(description="Servidor MCP del registro de contratos.")
    lector.add_argument("--hoy", type=_fecha, default=None, help="fecha AAAA-MM-DD")
    lector.add_argument("--salida", default=None, help="carpeta dentro de out/ (out/mcp/)")
    lector.add_argument("--usuario", default="analista", help="quién confirma los campos")
    opciones = lector.parse_args(argumentos)
    return Contexto(
        raiz=raiz,
        hoy=opciones.hoy or date.today(),
        sesion_id="mcp",
        carpeta_out=carpeta_salida(raiz, opciones.salida),
        usuario=opciones.usuario,
    )


async def _servir(contexto: Contexto) -> None:
    # Por stdio trabaja una sola persona: todas las llamadas comparten el mismo contexto.
    servidor = crear_servidor_mcp(lambda: contexto)
    async with stdio_server() as (lectura, escritura):
        await servidor.run(lectura, escritura, servidor.create_initialization_options())


def main(argumentos: list[str] | None = None) -> int:
    try:
        contexto = armar_contexto(argumentos)
    except ValueError as error:
        print(f"No se puede usar esa carpeta: {error}", file=sys.stderr)
        return 1
    print(
        f"Servidor MCP registro-contratos · hoy {contexto.hoy} · {contexto.usuario} · "
        f"trabaja en {contexto.carpeta_salida}",
        file=sys.stderr,
    )
    anyio.run(_servir, contexto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
