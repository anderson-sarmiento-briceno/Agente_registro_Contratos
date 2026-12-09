"""Pruebas de la página del chat (Paso 17), sin navegador y sin gastar.

- "/" sirve la página y "/web/…" sus archivos, con el tipo correcto;
- cada respuesta lleva los encabezados de seguridad (D102); /docs, una CSP más abierta;
- index.html no tiene scripts en línea, ni style="…", ni atributos onclick="…";
- el JavaScript no usa innerHTML, eval ni document.write (D101);
- API_HOY fija la fecha de las conversaciones (D104).
El Markdown se prueba aparte, con Node (tests/js/markdown.test.mjs).
"""

import re
from collections.abc import Callable
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.falso import ModeloFalso, responde
from registro_contratos.api.app import CARPETA_WEB, CSP_PAGINA, crear_app
from registro_contratos.config import Configuracion


@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


@pytest.fixture
def armar(raiz_copia: Path, instrucciones: Instrucciones) -> Callable[..., TestClient]:
    def _armar(config: Configuracion | None = None, guion: int = 0) -> TestClient:
        config = config or Configuracion(_env_file=None).model_copy(
            update={"anthropic_api_key": None}
        )
        falso = ModeloFalso([responde("Hola.")] * guion)
        app = crear_app(
            config=config, adaptador=falso, instrucciones=instrucciones, raiz=raiz_copia
        )
        return TestClient(app)

    return _armar


# --- La página y sus archivos ------------------------------------------------------------
def test_la_pagina_y_sus_archivos(armar: Callable[..., TestClient]) -> None:
    cliente = armar()
    pagina = cliente.get("/")
    assert pagina.status_code == 200
    assert pagina.headers["content-type"].startswith("text/html")
    assert '<script type="module" src="/web/app.js"></script>' in pagina.text
    for archivo, tipo in [
        ("app.js", "text/javascript"),
        ("markdown.js", "text/javascript"),
        ("avisos.js", "text/javascript"),
        ("estilos.css", "text/css"),
        ("favicon.svg", "image/svg+xml"),
    ]:
        respuesta = cliente.get(f"/web/{archivo}")
        assert respuesta.status_code == 200, archivo
        # Con nosniff, un .js servido como text/plain no se ejecutaría.
        assert respuesta.headers["content-type"].startswith(tipo), archivo


def test_un_archivo_que_no_existe_ni_se_sale_de_web(armar: Callable[..., TestClient]) -> None:
    cliente = armar()
    assert cliente.get("/web/no-existe.js").status_code == 404
    assert cliente.get("/web/../.env").status_code == 404
    assert cliente.get("/web/%2e%2e/.env").status_code == 404


# --- Encabezados de seguridad (D102) -------------------------------------------------------
@pytest.mark.parametrize("ruta", ["/", "/web/app.js", "/api/health", "/api/nada"])
def test_encabezados_de_seguridad(armar: Callable[..., TestClient], ruta: str) -> None:
    encabezados = armar().get(ruta).headers
    assert encabezados["content-security-policy"] == CSP_PAGINA
    assert "'unsafe-inline'" not in CSP_PAGINA
    assert encabezados["x-content-type-options"] == "nosniff"
    assert encabezados["x-frame-options"] == "DENY"
    assert encabezados["referrer-policy"] == "no-referrer"


def test_la_api_no_se_guarda_en_cache_y_la_pagina_si(armar: Callable[..., TestClient]) -> None:
    cliente = armar()
    assert cliente.get("/api/health").headers["cache-control"] == "no-store"
    assert "cache-control" not in cliente.get("/").headers


def test_docs_tiene_su_propia_politica(armar: Callable[..., TestClient]) -> None:
    docs = armar().get("/docs")
    assert docs.status_code == 200
    politica = docs.headers["content-security-policy"]
    assert "https://cdn.jsdelivr.net" in politica
    assert "frame-ancestors 'none'" in politica


# --- Nada de código en línea (D101, D102) --------------------------------------------------
class RevisorHtml(HTMLParser):
    """Anota lo que la CSP bloquearía: scripts con código adentro, style="…" y on…="…"."""

    def __init__(self) -> None:
        super().__init__()
        self.problemas: list[str] = []
        self._en_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        nombres = {nombre for nombre, _ in attrs}
        if tag == "script":
            self._en_script = True
            if "src" not in nombres:
                self.problemas.append("un <script> sin src")
        if tag == "style":
            self.problemas.append("un bloque <style>")
        for nombre in nombres:
            if nombre.startswith("on") or nombre == "style":
                self.problemas.append(f"el atributo {nombre} en <{tag}>")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._en_script = False

    def handle_data(self, data: str) -> None:
        if self._en_script and data.strip():
            self.problemas.append("código dentro de un <script>")


def test_index_no_tiene_codigo_en_linea() -> None:
    revisor = RevisorHtml()
    revisor.feed((CARPETA_WEB / "index.html").read_text(encoding="utf-8"))
    assert revisor.problemas == []


@pytest.mark.parametrize("archivo", ["app.js", "markdown.js", "avisos.js"])
def test_el_javascript_no_arma_html_como_texto(archivo: str) -> None:
    codigo = (CARPETA_WEB / archivo).read_text(encoding="utf-8")
    # Se quitan los comentarios: ahí se EXPLICA por qué no se usa innerHTML.
    sin_comentarios = re.sub(r"//[^\n]*|/\*.*?\*/", "", codigo, flags=re.DOTALL)
    for prohibido in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "setAttribute(\"style",
    ):
        assert prohibido not in sin_comentarios, f"{archivo} usa {prohibido}"


# --- La fecha de las conversaciones (D104) -------------------------------------------------
def test_api_hoy_fija_la_fecha_de_las_conversaciones(
    armar: Callable[..., TestClient],
) -> None:
    config = Configuracion(_env_file=None).model_copy(
        update={"anthropic_api_key": None, "api_hoy": date(2026, 9, 3)}
    )
    cliente = armar(config, guion=1)
    sesion_id = cliente.post("/api/chat", json={"message": "hola"}).json()["session_id"]
    assert cliente.get(f"/api/sessions/{sesion_id}").json()["today"] == "2026-09-03"


def test_api_hoy_vacia_es_la_fecha_del_servidor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_HOY", "")
    assert Configuracion(_env_file=None).api_hoy is None
    monkeypatch.setenv("API_HOY", "2026-09-03")
    assert Configuracion(_env_file=None).api_hoy == date(2026, 9, 3)
