"""Pruebas de scripts/chat.py con el modelo FALSO (Paso 13): se prueba lo que muestra el
chat sin gastar. El chat real solo se corre con aprobación."""

import importlib.util
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest

from registro_contratos.agente.llm.falso import ModeloFalso, pide, responde
from registro_contratos.config import RAIZ_PROYECTO


@pytest.fixture(scope="module")
def chat() -> ModuleType:
    """scripts/ no es un paquete, así que el script se carga desde su ruta."""
    ruta = RAIZ_PROYECTO / "scripts" / "chat.py"
    spec = importlib.util.spec_from_file_location("chat", ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _teclado(*lineas: str) -> Callable[[str], str]:
    """Hace de teclado: devuelve cada línea en orden y luego "fin de la entrada"."""
    pendientes: Iterator[str] = iter(lineas)

    def leer(_: str) -> str:
        try:
            return next(pendientes)
        except StopIteration as error:
            raise EOFError from error

    return leer


def test_muestra_la_tabla_de_herramientas_la_respuesta_y_el_costo(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falso = ModeloFalso(
        [
            pide("contratos_leer_buzon"),
            pide("contratos_confirmar_campo", {"mensaje_id": "msg-006", "campo": "valor",
                                               "decision": "aceptar"}),
            responde("Hay 6 mensajes. El valor espera su aprobación."),
        ]
    )
    codigo = chat.main(
        ["--hoy", "2026-09-03"], adaptador=falso, leer=_teclado("¿Qué hay?", "salir"),
        raiz=raiz_copia,
    )
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "hoy 2026-09-03" in salida
    assert "Trabaja en out/" in salida
    assert '1. ✓ contratos_leer_buzon {}' in salida
    assert "6 pendientes, 5 con contrato" in salida  # la frase del log
    assert "2. ⏸ contratos_confirmar_campo" in salida
    assert "esperan aprobación" in salida
    assert "Agente:\nHay 6 mensajes. El valor espera su aprobación." in salida
    assert "[turno: 360 tokens" in salida
    assert "Fin de la sesión" in salida
    # Escribió en la copia temporal, no en el proyecto.
    assert (raiz_copia / "out" / "log.jsonl").exists()


def test_la_salida_debe_estar_dentro_de_out(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = chat.main(
        ["--salida", "datos"], adaptador=ModeloFalso([]), leer=_teclado(), raiz=raiz_copia
    )
    assert codigo == 1
    assert "no está dentro de out/" in capsys.readouterr().out


def test_usa_la_carpeta_de_prueba_pedida(chat: ModuleType, raiz_copia: Path) -> None:
    falso = ModeloFalso([responde("Hola.")])
    chat.main(["--salida", "out/prueba"], adaptador=falso, leer=_teclado("Hola"), raiz=raiz_copia)
    assert (raiz_copia / "out" / "prueba" / "log.jsonl").exists()


def test_las_lineas_vacias_se_ignoran(chat: ModuleType, raiz_copia: Path) -> None:
    falso = ModeloFalso([])  # si se llamara al modelo, el guion vacío daría error
    assert chat.main([], adaptador=falso, leer=_teclado("", "   ", "salir"), raiz=raiz_copia) == 0
    assert falso.envios == []
