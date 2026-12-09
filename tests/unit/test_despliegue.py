"""Pruebas de los archivos de despliegue (Paso 20, D126-D129).

No construyen la imagen (eso lo hace el job "contenedor" del CI): solo leen el Dockerfile,
.dockerignore, docker-compose.yml y render.yaml para que un cambio descuidado no deje fuera
una carpeta que el programa necesita ni meta un secreto en la imagen.
"""

from __future__ import annotations

import re
from typing import cast

import yaml

from registro_contratos.config import RAIZ_PROYECTO

DOCKERFILE = (RAIZ_PROYECTO / "Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = (RAIZ_PROYECTO / ".dockerignore").read_text(encoding="utf-8").splitlines()


def _render() -> dict[str, object]:
    """El primer (y único) servicio de render.yaml."""
    contenido = yaml.safe_load((RAIZ_PROYECTO / "render.yaml").read_text(encoding="utf-8"))
    servicios = cast(list[dict[str, object]], contenido["services"])
    return servicios[0]


def test_el_contenedor_copia_lo_que_el_programa_lee() -> None:
    # El prompt, el conocimiento, las reglas, la página y los datos de ejemplo se leen
    # desde RAIZ_PROYECTO: si faltan, el servidor arranca pero falla al conversar.
    for carpeta in ("src", "config", "agente", "knowledge", "web", "datos"):
        assert re.search(rf"^COPY .*\b{carpeta}\b", DOCKERFILE, re.MULTILINE), carpeta


def test_el_contenedor_no_corre_como_root_y_revisa_su_salud() -> None:
    assert re.search(r"^USER app$", DOCKERFILE, re.MULTILINE)
    assert "HEALTHCHECK" in DOCKERFILE
    assert "/api/health" in DOCKERFILE
    # Sin dependencias de desarrollo y con las versiones exactas de uv.lock.
    assert "uv sync --locked --no-dev" in DOCKERFILE
    # Un solo proceso: las conversaciones y los topes viven en memoria (D94).
    assert "--workers 1" in DOCKERFILE
    assert "--proxy-headers" in DOCKERFILE


def test_la_imagen_no_lleva_secretos_ni_lo_generado() -> None:
    for patron in (".env", "out/", ".venv/", ".git/"):
        assert patron in DOCKERIGNORE, patron


def test_render_pide_la_clave_como_secreto_y_apaga_docs() -> None:
    servicio = _render()
    assert servicio["runtime"] == "docker"
    assert servicio["plan"] == "free"
    assert servicio["healthCheckPath"] == "/api/health"
    variables = {
        cast(str, v["key"]): v for v in cast(list[dict[str, object]], servicio["envVars"])
    }
    # La clave nunca tiene valor en el archivo: Render la pide en su panel.
    assert variables["ANTHROPIC_API_KEY"] == {"key": "ANTHROPIC_API_KEY", "sync": False}
    assert variables["API_DOCS"]["value"] == "false"


def test_compose_usa_el_env_local_y_guarda_out_en_un_volumen() -> None:
    contenido = yaml.safe_load(
        (RAIZ_PROYECTO / "docker-compose.yml").read_text(encoding="utf-8")
    )
    servicio = contenido["services"]["agente"]
    assert servicio["env_file"][0]["path"] == ".env"
    assert "salida:/app/out" in servicio["volumes"]
