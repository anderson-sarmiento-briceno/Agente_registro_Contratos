"""Pruebas de scripts/chat.py con el modelo FALSO (Paso 13): se prueba lo que muestra el
chat sin gastar. El chat real solo se corre con aprobación."""

import importlib.util
import shutil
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


ACEPTAR_VALOR: dict[str, object] = {
    "mensaje_id": "msg-006", "campo": "valor", "decision": "aceptar"
}
TARJETA = "Se confirmará «0» en valor de CM-2026-03 (msg-006), el valor propuesto."


def _con_tarjeta(*despues: str) -> ModeloFalso:
    """Un guion que extrae msg-006, pide confirmar el valor (una tarjeta) y responde; luego,
    lo que responda el modelo después."""
    return ModeloFalso(
        [
            pide("contratos_leer_buzon"),
            pide("contratos_extraer", {"mensaje_id": "msg-006"}),
            pide("contratos_confirmar_campo", ACEPTAR_VALOR),
            responde("El valor espera su aprobación."),
            *[responde(texto) for texto in despues],
        ]
    )


def test_muestra_la_tabla_la_tarjeta_y_aprueba_con_la_tecla_a(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falso = _con_tarjeta("Quedó confirmado el valor.")
    codigo = chat.main(
        ["--hoy", "2026-09-03", "--usuario", "laura"],
        adaptador=falso,
        leer=_teclado("¿Qué hay?", "a", "salir"),
        raiz=raiz_copia,
    )
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "laura · hoy 2026-09-03" in salida
    assert "Trabaja en out/" in salida
    assert '1. ✓ contratos_leer_buzon {}' in salida
    assert "6 pendientes, 5 con contrato" in salida  # la frase del log
    assert "3. ⏸ contratos_confirmar_campo" in salida
    assert "Agente:\nEl valor espera su aprobación." in salida
    assert "[turno: 480 tokens" in salida  # 4 llamadas al modelo falso de 120 tokens
    # La tarjeta, y lo que pasa al aprobarla.
    assert f"⏸ Confirmación conf-1 (1 abiertas)\n  {TARJETA}" in salida
    assert "1. ✓ contratos_confirmar_campo" in salida
    assert "valor: aceptar; quedan en revisión: fecha_inicio" in salida
    assert "Agente:\nQuedó confirmado el valor." in salida
    assert "Fin de la sesión" in salida
    # Escribió en la copia temporal, no en el proyecto.
    assert (raiz_copia / "out" / "log.jsonl").exists()


def test_un_si_en_la_tarjeta_no_aprueba_y_el_mensaje_nuevo_la_cancela(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falso = _con_tarjeta("Entendido, no confirmo nada.")
    chat.main(
        [], adaptador=falso, leer=_teclado("¿Qué hay?", "sí", "mejor no", "salir"),
        raiz=raiz_copia,
    )
    salida = capsys.readouterr().out
    assert "Quedan abiertas." in salida
    assert "1. ⊗ contratos_confirmar_campo" in salida
    assert "cancelada por un mensaje nuevo (conf-1)" in salida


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


def test_con_piloto_trabaja_sobre_el_lote_del_piloto(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Paso 22: el chat lee piloto/buzon/ (8 mensajes) en out/piloto/chat/, con la fecha
    # del lote; el costo sigue en out/costos.jsonl del proyecto.
    shutil.copytree(RAIZ_PROYECTO / "piloto", raiz_copia / "piloto")
    falso = ModeloFalso([pide("contratos_leer_buzon"), responde("Hay 8.")])
    codigo = chat.main(["--piloto"], adaptador=falso, leer=_teclado("¿Qué hay?"), raiz=raiz_copia)
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "hoy 2026-09-03" in salida
    assert "Trabaja en out/piloto/chat/out/" in salida
    assert "8 pendientes" in salida
    assert (raiz_copia / "out" / "piloto" / "chat" / "out" / "log.jsonl").exists()
    # El buzón de ejemplo de la copia no se tocó.
    assert not (raiz_copia / "out" / "log.jsonl").exists()


def test_piloto_no_se_combina_con_salida(
    chat: ModuleType, raiz_copia: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = chat.main(
        ["--piloto", "--salida", "out/x"], adaptador=ModeloFalso([]), leer=_teclado(),
        raiz=raiz_copia,
    )
    assert codigo == 1
    assert "no use --salida" in capsys.readouterr().out


def test_las_lineas_vacias_se_ignoran(chat: ModuleType, raiz_copia: Path) -> None:
    falso = ModeloFalso([])  # si se llamara al modelo, el guion vacío daría error
    assert chat.main([], adaptador=falso, leer=_teclado("", "   ", "salir"), raiz=raiz_copia) == 0
    assert falso.envios == []
