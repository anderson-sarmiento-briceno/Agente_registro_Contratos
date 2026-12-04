"""Pruebas de scripts/probar_modelo.py con el modelo FALSO (Paso 11): se prueba qué muestra
el script sin hacer la llamada real, que gasta dinero y solo se corre con aprobación."""

import importlib.util
from types import ModuleType

import pytest

from registro_contratos.agente.instrucciones import cargar_instrucciones
from registro_contratos.agente.llm.costos import costo_aproximado, texto_costo
from registro_contratos.agente.llm.falso import ModeloFalso, pide, responde
from registro_contratos.agente.llm.tipos import ErrorLLM, Uso
from registro_contratos.config import RAIZ_PROYECTO


@pytest.fixture(scope="module")
def script() -> ModuleType:
    """scripts/ no es un paquete, así que el script se carga desde su ruta."""
    ruta = RAIZ_PROYECTO / "scripts" / "probar_modelo.py"
    spec = importlib.util.spec_from_file_location("probar_modelo", ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_muestra_la_herramienta_que_pide_el_modelo(
    script: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    falso = ModeloFalso([pide("contratos_leer_buzon", texto="Reviso el buzón.")])
    assert script.main([], adaptador=falso) == 0
    salida = capsys.readouterr().out
    assert "Herramientas ofrecidas (7)" in salida
    assert "1. contratos_leer_buzon {}" in salida
    assert "Reviso el buzón." in salida
    assert "No se ejecutó ninguna herramienta" in salida
    # Se envió el prompt real y la pregunta por defecto, nada más (ningún dato de contratos).
    [envio] = falso.envios
    assert envio.sistema == cargar_instrucciones().texto
    assert [m.rol for m in envio.mensajes] == ["usuario"]
    assert f"Instrucciones: {cargar_instrucciones().version}" in salida


def test_acepta_otra_pregunta(script: ModuleType) -> None:
    falso = ModeloFalso([responde("Ninguno vence pronto.")])
    assert script.main(["--pregunta", "¿Qué vence pronto?"], adaptador=falso) == 0
    [mensaje] = falso.envios[0].mensajes
    assert mensaje == mensaje.del_usuario("¿Qué vence pronto?")


def test_un_error_del_modelo_se_explica_y_termina_con_codigo_1(
    script: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    caida = ErrorLLM("La clave no es válida.", reintentable=False, causa="credenciales")
    assert script.main([], adaptador=ModeloFalso([caida])) == 1
    assert "No se pudo hablar con el modelo: La clave no es válida." in capsys.readouterr().out


def test_costo_aproximado() -> None:
    uso = Uso(entrada=1_000_000, salida=1_000_000, cache_leida=1_000_000)
    # 0,10 (entrada) + 0,50 (salida) + 0,01 (caché leída a 0,1 veces la entrada)
    assert costo_aproximado("claude-haiku-5-5", uso) == pytest.approx(0.61)
    assert costo_aproximado("otro-modelo", uso) is None
    assert texto_costo("claude-haiku-5-5", Uso(cache_escrita=8534)) == "≈ US$0.00107"
    assert texto_costo("otro-modelo", uso) == "tarifa desconocida"
