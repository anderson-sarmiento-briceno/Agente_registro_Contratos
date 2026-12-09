"""Arma la carpeta modulo/ para usar el agente en otras plataformas (Paso 21, D137).

Tres archivos, todos GENERADOS (nunca se editan a mano) desde las mismas fuentes que usa
nuestro agente, para que no haya copias distintas:

- modulo/agent.md: el COMPORTAMIENTO (agente/prompt.md) con un encabezado para plataformas
  de agentes (por ejemplo, los subagentes de Claude Code): nombre, descripción y la lista
  de herramientas, que sale del registro;
- modulo/skill/registro-contratos/SKILL.md: el CONOCIMIENTO (knowledge/registro-contratos.md)
  más los valores configurados de config/reglas.yaml, escritos igual que para nuestro
  modelo (umbrales, días de alerta, países…);
- modulo/LEEME.md: la guía para conectarlo, con las versiones de cada pieza.

Si cambia el prompt, el conocimiento, las reglas o una herramienta, se corre
`uv run python scripts/exportar_modulo.py`. Una prueba (y el CI) falla si modulo/ quedó
desactualizado.
"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.instrucciones import (
    RUTA_CONOCIMIENTO,
    RUTA_PROMPT,
    Instrucciones,
    cargar_instrucciones,
    valores_configurados,
)
from registro_contratos.dominio.alertas import CARPETA_PLANTILLAS
from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas
from registro_contratos.herramientas.base import REGISTRO, Registro
from registro_contratos.reutilizable.servidor_mcp import HERRAMIENTAS_EN_LINEA, NOMBRE_SERVIDOR

CARPETA_MODULO = "modulo"
ARCHIVO_AGENTE = "agent.md"
ARCHIVO_SKILL = "skill/registro-contratos/SKILL.md"
ARCHIVO_LEEME = "LEEME.md"
PLANTILLA_LEEME = "leeme_modulo.md.j2"  # en src/registro_contratos/plantillas/
# La demo en línea (Paso 20). Va en la guía; si el servicio cambia de nombre, se cambia aquí.
URL_EN_LINEA = "https://registro-contratos-onss.onrender.com"

AVISO_GENERADO = (
    "<!-- Archivo generado por scripts/exportar_modulo.py desde {fuente}. "
    "No lo edite a mano: cambie la fuente y vuelva a exportar. -->"
)

DESCRIPCION_AGENTE = (
    "Registra en el maestro de contratos vigentes los contratos y otrosíes que llegan al "
    "buzón: los extrae, los clasifica contra el maestro, pide a la analista confirmar lo "
    "dudoso y genera las alertas de vencimientos y pólizas."
)
DESCRIPCION_SKILL = (
    "Conocimiento del proceso de registro de contratos vigentes: qué es el maestro, cómo se "
    "clasifica cada mensaje (nuevo, actualización, duplicado, rechazado), qué campos van a "
    "revisión, las pólizas y las alertas. Úsala al trabajar con el buzón de contratos o el "
    "maestro."
)


def archivos_del_modulo(
    raiz: Path, *, registro: Registro = REGISTRO, url_en_linea: str = URL_EN_LINEA
) -> dict[str, str]:
    """El contenido de cada archivo de modulo/, por su ruta relativa (con "/").
    No escribe nada: así la prueba puede comparar con lo que hay en el disco."""
    reglas = cargar_reglas(ruta_reglas(raiz))
    instrucciones = cargar_instrucciones(raiz, reglas)
    nombres = [h.nombre for h in registro.todas()]
    return {
        ARCHIVO_AGENTE: agente_md(instrucciones, nombres),
        ARCHIVO_SKILL: skill_md(instrucciones, reglas),
        ARCHIVO_LEEME: leeme_md(instrucciones, nombres, url_en_linea),
    }


def escribir_modulo(raiz: Path, archivos: dict[str, str]) -> list[Path]:
    """Escribe los archivos en <raiz>/modulo/ (escritura segura, con LF) y devuelve las
    rutas escritas."""
    rutas = []
    for relativa, contenido in archivos.items():
        ruta = raiz / CARPETA_MODULO / relativa
        escribir_texto_seguro(ruta, contenido)
        rutas.append(ruta)
    return rutas


def desactualizados(raiz: Path, archivos: dict[str, str]) -> list[str]:
    """Los archivos de modulo/ que faltan o no coinciden con lo que se generaría."""
    distintos = []
    for relativa, contenido in archivos.items():
        ruta = raiz / CARPETA_MODULO / relativa
        actual = ruta.read_text(encoding="utf-8") if ruta.exists() else None
        if actual != contenido:
            distintos.append(relativa)
    return distintos


# --- Cada archivo ---------------------------------------------------------------------
def agente_md(instrucciones: Instrucciones, herramientas: list[str]) -> str:
    """El prompt con el encabezado de un subagente. Las herramientas se nombran como las
    ve una aplicación conectada por MCP: mcp__<servidor>__<herramienta>."""
    lista = ", ".join(f"mcp__{NOMBRE_SERVIDOR}__{nombre}" for nombre in herramientas)
    fuente = f"{'/'.join(RUTA_PROMPT)} (versión {instrucciones.prompt.encabezado.version})"
    return _con_encabezado(
        {"name": NOMBRE_SERVIDOR, "description": DESCRIPCION_AGENTE, "tools": lista},
        AVISO_GENERADO.format(fuente=fuente),
        instrucciones.prompt.texto,
        "Para conocer el proceso a fondo, usa la skill `registro-contratos` "
        "(modulo/skill/registro-contratos/SKILL.md).",
    )


def skill_md(instrucciones: Instrucciones, reglas: Reglas) -> str:
    """El conocimiento y los valores configurados, con el encabezado de una skill."""
    fuente = (
        f"{'/'.join(RUTA_CONOCIMIENTO)} (versión {instrucciones.conocimiento.encabezado.version}) "
        f"y config/reglas.yaml (versión {reglas.version})"
    )
    return _con_encabezado(
        {"name": "registro-contratos", "description": DESCRIPCION_SKILL},
        AVISO_GENERADO.format(fuente=fuente),
        instrucciones.conocimiento.texto,
        valores_configurados(reglas),
    )


def leeme_md(instrucciones: Instrucciones, herramientas: list[str], en_linea: str) -> str:
    """La guía para conectar el módulo, desde la plantilla plantillas/leeme_modulo.md.j2.
    También es generada: lleva las versiones y la lista de herramientas."""
    entorno = Environment(
        loader=FileSystemLoader(CARPETA_PLANTILLAS),
        undefined=StrictUndefined,  # un dato que falta hace fallar, no deja un hueco
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        autoescape=False,  # es Markdown, no HTML
    )
    return entorno.get_template(PLANTILLA_LEEME).render(
        aviso=AVISO_GENERADO.format(fuente=f"plantillas/{PLANTILLA_LEEME}"),
        herramientas=herramientas,
        en_linea_disponibles=HERRAMIENTAS_EN_LINEA,
        servidor=NOMBRE_SERVIDOR,
        en_linea=en_linea,
        version_prompt=instrucciones.prompt.encabezado.version,
        version_conocimiento=instrucciones.conocimiento.encabezado.version,
        version_reglas=instrucciones.version_reglas,
    )


# --- Piezas internas --------------------------------------------------------------------
def _con_encabezado(campos: dict[str, str], *partes: str) -> str:
    """Un encabezado YAML simple (clave: valor en una línea) y las partes separadas por
    una línea en blanco. Los valores van entre comillas dobles para que ":" o "," no
    rompan el YAML."""
    encabezado = "\n".join(f'{clave}: "{_comillas(valor)}"' for clave, valor in campos.items())
    cuerpo = "\n\n".join(parte.strip() for parte in partes)
    return f"---\n{encabezado}\n---\n\n{cuerpo}\n"


def _comillas(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace('"', '\\"')

