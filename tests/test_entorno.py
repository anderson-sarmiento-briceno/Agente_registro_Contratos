"""Pruebas del Paso 1: el paquete se instala, la configuración carga sin clave y
el script de los HTML arma bien la página."""

import html
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

import registro_contratos
from registro_contratos.config import MODELO_POR_DEFECTO, RAIZ_PROYECTO, Configuracion


def _cargar_regenerar_html() -> ModuleType:
    """scripts/ no es un paquete, así que el script se carga desde su ruta."""
    ruta = RAIZ_PROYECTO / "scripts" / "regenerar_html.py"
    spec = importlib.util.spec_from_file_location("regenerar_html", ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


regenerar_html = _cargar_regenerar_html()


def test_paquete_instalado() -> None:
    assert registro_contratos.__version__ == "0.1.0"


def test_raiz_del_proyecto_tiene_los_datos() -> None:
    # Las rutas se resuelven desde la raíz, no desde donde se corra el comando.
    assert (RAIZ_PROYECTO / "datos" / "maestro-contratos.csv").is_file()


def test_configuracion_sin_clave(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sin .env ni variables: el programa arranca igual (el núcleo no necesita el modelo).
    for variable in ("ANTHROPIC_API_KEY", "LLM_MODELO", "LLM_ESFUERZO"):
        monkeypatch.delenv(variable, raising=False)
    config = Configuracion(_env_file=None)
    assert not config.tiene_clave
    assert config.llm_modelo == MODELO_POR_DEFECTO
    assert config.llm_esfuerzo is None


def test_variables_vacias_cuentan_como_no_definidas(monkeypatch: pytest.MonkeyPatch) -> None:
    # Así queda un .env copiado de .env.example sin llenar.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("LLM_MODELO", "")
    monkeypatch.setenv("LLM_ESFUERZO", "  ")
    config = Configuracion(_env_file=None)
    assert not config.tiene_clave
    assert config.llm_modelo == MODELO_POR_DEFECTO
    assert config.llm_esfuerzo is None


def test_la_clave_no_se_imprime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba-123")
    config = Configuracion(_env_file=None)
    assert config.tiene_clave
    assert "clave-de-prueba-123" not in repr(config)
    assert "clave-de-prueba-123" not in str(config.model_dump())


def test_enlaces_md_pasan_a_html() -> None:
    texto = "Ver [plan](PLAN.md), [paso](SOLUCION.md#paso-1) y [web](https://x.org/a.md)."
    assert regenerar_html.cambiar_enlaces_a_html(texto) == (
        "Ver [plan](PLAN.html), [paso](SOLUCION.html#paso-1) y [web](https://x.org/a.md)."
    )


def test_el_markdown_no_cierra_el_script() -> None:
    js = regenerar_html.markdown_a_js('Un "texto" con </script> y tildes: año')
    assert "</" not in js
    assert js == '"Un \\"texto\\" con <\\/script> y tildes: año"'


def test_armar_html_reemplaza_markdown_y_titulo() -> None:
    plantilla = '<title>Viejo</title>\n<script>\n  const md = "# viejo";\n</script>\n'
    resultado = regenerar_html.armar_html(plantilla, "# Nuevo\n\nHola", "Nuevo & más")
    assert '  const md = "# Nuevo\\n\\nHola";' in resultado
    assert "<title>Nuevo &amp; más</title>" in resultado


def test_plantilla_rota_da_error_claro() -> None:
    with pytest.raises(ValueError, match="const md"):
        regenerar_html.armar_html("<title>x</title>", "# hola", "x")


def test_documentos_html_al_dia() -> None:
    # Si alguien edita un .md y olvida regenerar, esta prueba lo avisa.
    plantilla = regenerar_html.leer_texto(regenerar_html.PLANTILLA)
    for nombre in regenerar_html.DOCUMENTOS:
        ruta_md: Path = RAIZ_PROYECTO / nombre
        ruta_html = ruta_md.with_suffix(".html")
        if not ruta_md.exists() or not ruta_html.exists():
            continue
        coincidencia = regenerar_html.PATRON_TITULO.search(regenerar_html.leer_texto(ruta_html))
        assert coincidencia is not None
        titulo = html.unescape(coincidencia.group("titulo").strip())
        esperado = regenerar_html.armar_html(plantilla, regenerar_html.leer_texto(ruta_md), titulo)
        assert regenerar_html.leer_texto(ruta_html) == esperado, (
            f"{ruta_html.name} no está al día: corre scripts/regenerar_html.py"
        )
