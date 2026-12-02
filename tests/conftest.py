"""Piezas compartidas por las pruebas."""

import shutil
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO


@pytest.fixture
def raiz_copia(tmp_path: Path) -> Path:
    """Una raíz de proyecto temporal con una COPIA de datos/.

    Las pruebas que necesitan un dato roto lo rompen aquí, nunca en datos/ (que es
    solo lectura). pytest borra la carpeta temporal al terminar."""
    shutil.copytree(RAIZ_PROYECTO / "datos", tmp_path / "datos")
    return tmp_path
