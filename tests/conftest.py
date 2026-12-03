"""Piezas compartidas por las pruebas."""

import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas
from registro_contratos.herramientas.base import REGISTRO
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


HOY = date(2026, 9, 3)
MOMENTO = datetime(2026, 9, 3, 15, 30, tzinfo=UTC)


@pytest.fixture
def buzon_procesado(tmp_path: Path) -> Contexto:
    """Un contexto con los 6 mensajes ya procesados, como lo haría la analista:
    registra msg-001 a msg-005, confirma los 4 campos de msg-006 (acepta el valor 0, el
    inicio y la póliza; corrige el fin a 2027-08-31) y registra msg-006.
    Lee los datos reales (solo lectura) y escribe en un out/ temporal, con fecha y reloj
    fijos para que el resultado sea siempre el mismo."""
    ctx = Contexto(
        raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out", reloj=lambda: MOMENTO
    )

    def llamar(nombre: str, **argumentos: object) -> None:
        resultado = REGISTRO.ejecutar(nombre, argumentos, ctx)
        assert resultado.ok, resultado.error

    for mensaje_id in ("msg-001", "msg-002", "msg-003", "msg-004", "msg-006"):
        llamar("contratos_extraer", mensaje_id=mensaje_id)
    for mensaje_id in ("msg-001", "msg-002", "msg-003", "msg-004", "msg-005"):
        llamar("contratos_registrar", mensaje_id=mensaje_id)
    for campo in ("valor", "fecha_inicio", "requiere_poliza"):
        llamar(
            "contratos_confirmar_campo", mensaje_id="msg-006", campo=campo, decision="aceptar"
        )
    llamar(
        "contratos_confirmar_campo",
        mensaje_id="msg-006",
        campo="fecha_fin",
        decision="corregir",
        valor="2027-08-31",
    )
    llamar("contratos_registrar", mensaje_id="msg-006")
    return ctx
