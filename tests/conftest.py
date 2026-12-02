"""Piezas compartidas por las pruebas."""

import shutil
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas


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
