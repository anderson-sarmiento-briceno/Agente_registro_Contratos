"""Piezas compartidas por las pruebas."""

import shutil
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import contexto_de_demo, procesar_buzon
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas
from registro_contratos.herramientas.contexto import Contexto


@pytest.fixture
def raiz_copia(tmp_path: Path) -> Path:
    """Una raíz de proyecto temporal con una COPIA de datos/ y de config/.

    Las pruebas que necesitan un dato o una regla rotos los rompen aquí, nunca en los
    originales. pytest borra la carpeta temporal al terminar."""
    shutil.copytree(RAIZ_PROYECTO / "datos", tmp_path / "datos")
    shutil.copytree(RAIZ_PROYECTO / "config", tmp_path / "config")
    return tmp_path


@pytest.fixture(scope="session")
def reglas() -> Reglas:
    """Las reglas reales de config/reglas.yaml."""
    return cargar_reglas(ruta_reglas(RAIZ_PROYECTO))


@pytest.fixture
def buzon_procesado(tmp_path: Path) -> Contexto:
    """Un contexto con los 6 mensajes ya procesados como en la demo (Paso 10): registra
    msg-001 a msg-005 y, después de que la analista confirma sus 4 campos, msg-006.
    Lee los datos reales (solo lectura) y escribe en un out/ temporal, con fecha y reloj
    fijos. La secuencia vive en registro_contratos/demostracion.py, una sola vez."""
    ctx = contexto_de_demo(tmp_path / "out")
    resultado = procesar_buzon(ctx)
    assert resultado.ok, resultado.inesperados
    return ctx
