"""Pruebas de lo que el Paso 13 agregó al log: la línea de cada llamada al modelo (D73) y
la lectura de la última frase de una herramienta (D74)."""

import json
from pathlib import Path

from registro_contratos.observabilidad import (
    registrar_llamada,
    registrar_llamada_modelo,
    ultimo_resumen,
)


def test_la_llamada_al_modelo_guarda_solo_numeros_y_nombres_tecnicos(tmp_path: Path) -> None:
    ruta = tmp_path / "log.jsonl"
    registrar_llamada_modelo(
        ruta,
        sesion_id="abc",
        modelo="claude-haiku-5-5",
        instrucciones="prompt v1 · conocimiento v1 · reglas v1",
        motivo_fin="herramientas",
        entrada=4,
        salida=33,
        cache_leida=8534,
        cache_escrita=0,
    )
    [linea] = [json.loads(texto) for texto in ruta.read_text(encoding="utf-8").splitlines()]
    assert linea["evento"] == "llamada_modelo"
    assert linea["tokens_cache_leida"] == 8534
    assert linea["instrucciones"] == "prompt v1 · conocimiento v1 · reglas v1"
    assert "ts" in linea


def test_ultimo_resumen_de_una_herramienta(tmp_path: Path) -> None:
    ruta = tmp_path / "log.jsonl"
    assert ultimo_resumen(ruta, "contratos_extraer") is None  # todavía no hay log
    registrar_llamada(
        ruta, herramienta="contratos_extraer", sesion_id=None, mensaje_id="msg-001",
        ok=True, resumen="CT-2026-015: 0 campos en revisión",
    )
    assert ultimo_resumen(ruta, "contratos_extraer") == "CT-2026-015: 0 campos en revisión"
    # Si la última línea es de otra herramienta, no se confunde.
    assert ultimo_resumen(ruta, "contratos_validar") is None


def test_ultimo_resumen_con_un_log_danado(tmp_path: Path) -> None:
    ruta = tmp_path / "log.jsonl"
    ruta.write_text("esto no es json\n", encoding="utf-8")
    assert ultimo_resumen(ruta, "contratos_extraer") is None
