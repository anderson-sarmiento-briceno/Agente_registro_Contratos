"""Regenera los HTML de los documentos a partir de su Markdown.

Cada HTML es la misma plantilla (la de PLAN-agente-registro-contratos.html) con el
Markdown metido en una línea de JavaScript:  const md = "...";
En el navegador, la librería `marked` convierte ese texto en la página.

Qué hace este script, por cada documento que exista:
1. lee el .md,
2. cambia los enlaces a otros .md por .html (para navegar entre las páginas),
3. lo convierte en un texto JSON válido para JavaScript y cambia "</" por "<\\/"
   (si no, un "</script>" dentro del Markdown cerraría el bloque de código),
4. lo pone en la plantilla, conservando el <title> que ya tenía la página,
5. escribe el .html al lado del .md.

Uso:  uv run python scripts/regenerar_html.py
"""

import html
import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLA = RAIZ / "PLAN-agente-registro-contratos.html"

# Documentos que tienen versión HTML. Los que todavía no existen se saltan.
DOCUMENTOS = (
    "PLAN-agente-registro-contratos.md",
    "SOLUCION.md",
    "README.md",
    "modulo/LEEME.md",
)

# La línea con el Markdown: sangría + const md = "..."; (el JSON no tiene saltos de
# línea reales, así que la línea completa es una sola).
PATRON_LINEA_MD = re.compile(r'^(?P<sangria>[ \t]*)const md = ".*";[ \t]*$', re.MULTILINE)
PATRON_TITULO = re.compile(r"<title>(?P<titulo>.*?)</title>", re.DOTALL)
# Un enlace Markdown cuyo destino termina en .md (con un #ancla opcional): [texto](X.md#a)
PATRON_ENLACE_MD = re.compile(r"\]\((?P<destino>[^)\s]+?)\.md(?P<ancla>#[^)\s]*)?\)")


def cambiar_enlaces_a_html(markdown: str) -> str:
    """Cambia [texto](OTRO.md) por [texto](OTRO.html). Deja quietos los enlaces web
    (http/https), porque esos apuntan a archivos de otro sitio."""

    def reemplazar(coincidencia: re.Match[str]) -> str:
        destino = coincidencia.group("destino")
        if destino.startswith(("http://", "https://")):
            return coincidencia.group(0)
        return f"]({destino}.html{coincidencia.group('ancla') or ''})"

    return PATRON_ENLACE_MD.sub(reemplazar, markdown)


def markdown_a_js(markdown: str) -> str:
    """Convierte el Markdown en un texto de JavaScript entre comillas.
    ensure_ascii=False deja las tildes como están (más legible y más corto)."""
    return json.dumps(markdown, ensure_ascii=False).replace("</", "<\\/")


def titulo_desde_markdown(markdown: str) -> str:
    """Título para una página nueva: el primer encabezado "# ..." del documento."""
    for linea in markdown.splitlines():
        if linea.startswith("# "):
            return linea[2:].strip()
    return "Documento"


def armar_html(plantilla: str, markdown: str, titulo: str) -> str:
    """Pone el Markdown y el título en la plantilla. Falla con un error claro si la
    plantilla no tiene exactamente una línea `const md = "...";` o un <title>."""
    lineas_md = PATRON_LINEA_MD.findall(plantilla)
    if len(lineas_md) != 1:
        raise ValueError(f"la plantilla debe tener 1 línea 'const md', tiene {len(lineas_md)}")
    if not PATRON_TITULO.search(plantilla):
        raise ValueError("la plantilla no tiene <title>")

    js = markdown_a_js(cambiar_enlaces_a_html(markdown))
    # Se usan funciones en lugar de texto de reemplazo para que re.sub no interprete
    # las barras invertidas del JSON (por ejemplo, "\n") como códigos especiales.
    resultado = PATRON_LINEA_MD.sub(lambda m: f'{m.group("sangria")}const md = {js};', plantilla)
    return PATRON_TITULO.sub(lambda _: f"<title>{html.escape(titulo)}</title>", resultado, count=1)


def leer_texto(ruta: Path) -> str:
    """Lee en bytes y decodifica, para conservar los saltos de línea tal como están
    (read_text en Windows los convertiría)."""
    return ruta.read_bytes().decode("utf-8")


def regenerar(ruta_md: Path, plantilla: str) -> Path:
    """Regenera el HTML de un documento y devuelve su ruta."""
    ruta_html = ruta_md.with_suffix(".html")
    markdown = leer_texto(ruta_md)
    titulo = titulo_desde_markdown(markdown)
    if ruta_html.exists():  # si la página ya existe, se respeta su título
        coincidencia = PATRON_TITULO.search(leer_texto(ruta_html))
        if coincidencia:
            titulo = html.unescape(coincidencia.group("titulo").strip())
    ruta_html.write_bytes(armar_html(plantilla, markdown, titulo).encode("utf-8"))
    return ruta_html


def main() -> int:
    """Regenera todos los documentos que existan. Devuelve 0 si todo salió bien."""
    plantilla = leer_texto(PLANTILLA)
    for nombre in DOCUMENTOS:
        ruta_md = RAIZ / nombre
        if not ruta_md.exists():
            print(f"  -  {nombre}: no existe todavía, se salta")
            continue
        try:
            ruta_html = regenerar(ruta_md, plantilla)
        except (OSError, ValueError) as error:
            print(f"  X  {nombre}: {error}")
            return 1
        print(f"  ok {ruta_html.relative_to(RAIZ).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
