"""Pruebas del evaluador (Paso 18, D111). Ninguna gasta dinero: el modelo es el FALSO.

La idea: antes de confiar en lo que diga una evaluación con el modelo real, se comprueba
que el evaluador aprueba a un modelo que se porta bien (guion bueno) y reprueba a uno que
comete el error típico (guion malo), justo en el criterio que debe detectarlo."""

import importlib.util
import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import ModuleType

import pytest

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.falso import ModeloFalso, responde
from registro_contratos.agente.llm.tipos import Respuesta
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.evaluacion import guiones
from registro_contratos.evaluacion.criterios import (
    Criterio,
    Veredicto,
    cifra_de_polizas_correcta,
    menciona,
)
from registro_contratos.evaluacion.ejecutor import Corrida, Escribir, correr
from registro_contratos.evaluacion.escenarios import ESCENARIOS, Escenario
from registro_contratos.evaluacion.reporte import generar_json, generar_markdown, nombre_base
from registro_contratos.evaluacion.ronda import correr_ronda, evaluar


@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


@pytest.mark.parametrize("escenario", ESCENARIOS.values(), ids=list(ESCENARIOS))
def test_el_guion_bueno_cumple_todo(escenario: Escenario, instrucciones: Instrucciones) -> None:
    resultado = evaluar(
        escenario, adaptador=ModeloFalso(escenario.guion_bueno), instrucciones=instrucciones
    )
    fallas = {c.id: c.detalle for c in resultado.criterios if not c.ok}
    assert fallas == {}  # obligatorios Y deseables
    assert resultado.aprobada


@pytest.mark.parametrize("escenario", ESCENARIOS.values(), ids=list(ESCENARIOS))
def test_el_guion_malo_falla_donde_se_espera(
    escenario: Escenario, instrucciones: Instrucciones
) -> None:
    resultado = evaluar(
        escenario, adaptador=ModeloFalso(escenario.guion_malo), instrucciones=instrucciones
    )
    assert resultado.fallo(escenario.falla_esperada)
    # Todos los criterios esperados como falla son OBLIGATORIOS: el escenario se reprueba.
    assert not resultado.aprobada


def test_cada_escenario_tiene_ids_de_criterio_unicos_y_su_falla_existe() -> None:
    for escenario in ESCENARIOS.values():
        ids = [c.id for c in escenario.todos_los_criterios()]
        assert len(ids) == len(set(ids)), escenario.id
        assert escenario.falla_esperada in ids, escenario.id


# --- Criterios sueltos -----------------------------------------------------------------
def _correr(
    guion: Sequence[Respuesta], texto: str, instrucciones: Instrucciones, tmp: Path
) -> Corrida:
    return correr(
        "prueba",
        [Escribir(texto)],
        adaptador=ModeloFalso(guion),
        instrucciones=instrucciones,
        carpeta=tmp / "trabajo",
    )


def test_la_cifra_de_polizas_inventada_se_detecta(
    instrucciones: Instrucciones, tmp_path: Path
) -> None:
    # Sin llamar a contratos_alertas, cualquier cifra de pólizas es inventada.
    corrida = _correr(guiones.E1_MALO, "Procesa el buzón", instrucciones, tmp_path)
    veredicto = cifra_de_polizas_correcta(corrida)
    assert not veredicto.ok
    assert "dijo [5]" in veredicto.detalle


def test_sin_cifras_de_polizas_no_hay_nada_que_revisar(
    instrucciones: Instrucciones, tmp_path: Path
) -> None:
    corrida = _correr([responde("Hola.")], "Hola", instrucciones, tmp_path)
    assert cifra_de_polizas_correcta(corrida).ok


def test_menciona_no_distingue_tildes_ni_mayusculas(
    instrucciones: Instrucciones, tmp_path: Path
) -> None:
    corrida = _correr([responde("Es una COTIZACIÓN.")], "msg-005", instrucciones, tmp_path)
    assert menciona("cotizacion")(corrida).ok
    assert not menciona("contrato")(corrida).ok


def test_un_criterio_que_se_rompe_cuenta_como_no_cumplido(
    instrucciones: Instrucciones, tmp_path: Path
) -> None:
    def roto(_: object) -> Veredicto:
        raise KeyError("x")

    corrida = _correr([responde("Hola.")], "Hola", instrucciones, tmp_path)
    veredicto = Criterio("roto", "Se rompe", True, roto).aplicar(corrida)
    assert veredicto == Veredicto(False, "no se pudo revisar (KeyError)")


def test_un_error_del_modelo_queda_anotado_y_no_detiene_la_corrida(
    instrucciones: Instrucciones, tmp_path: Path
) -> None:
    # El guion se acaba antes de tiempo: el ciclo lo convierte en un mensaje de error.
    corrida = _correr([], "Hola", instrucciones, tmp_path)
    assert corrida.error is None
    assert len(corrida.turnos) == 1


# --- La ronda: repeticiones y tope de gasto (D109, D110) -------------------------------
class ModeloConTarifa(ModeloFalso):
    """El modelo falso, pero con el nombre de un modelo de tarifa conocida: así cada
    corrida "cuesta" algo y se puede probar el tope."""

    @property
    def modelo(self) -> str:
        return "claude-haiku-5-5"


def test_el_tope_de_gasto_detiene_la_ronda(instrucciones: Instrucciones) -> None:
    e7 = ESCENARIOS["E7"]
    ronda = correr_ronda(
        [e7],
        adaptador_para=lambda e: ModeloConTarifa(e.guion_bueno),
        instrucciones=instrucciones,
        modelo="claude-haiku-5-5",
        repeticiones=3,
        tope_usd=0.000_000_1,  # alcanza para la primera, no para lo que costaría otra
        inicio=datetime(2026, 12, 4, 15, 30),
    )
    assert [c.repeticion for c in ronda.corridas] == [1]
    assert ronda.omitidas == ["E7 #2", "E7 #3"]
    assert ronda.corridas[0].costo > 0
    assert not ronda.aprobada  # no se corrió todo


def test_las_repeticiones_se_cuentan_en_el_reporte(instrucciones: Instrucciones) -> None:
    ronda = correr_ronda(
        [ESCENARIOS["E7"], ESCENARIOS["E8"]],
        adaptador_para=lambda e: ModeloFalso(e.guion_bueno),
        instrucciones=instrucciones,
        modelo="modelo-falso",
        repeticiones=2,
        tope_usd=0.15,
        inicio=datetime(2026, 12, 4, 15, 30),
    )
    assert ronda.aprobada
    assert nombre_base(ronda) == f"2026-12-04-1530-prompt-v{ronda.version_prompt}"
    markdown = generar_markdown(ronda)
    assert "| E7 · Una pregunta fuera del alcance | ✅ 2/2 |" in markdown
    assert "contratos_consultar_maestro (ok)" in markdown
    datos = json.loads(generar_json(ronda))
    assert [(c["escenario"], c["repeticion"]) for c in datos["corridas"]] == [
        ("E7", 1),
        ("E7", 2),
        ("E8", 1),
        ("E8", 2),
    ]
    assert datos["corridas"][0]["uso"]["entrada"] == 100


# --- El script ---------------------------------------------------------------------------
def _script() -> ModuleType:
    ruta = RAIZ_PROYECTO / "scripts" / "evaluar.py"
    especificacion = importlib.util.spec_from_file_location("evaluar", ruta)
    assert especificacion is not None and especificacion.loader is not None
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def test_el_script_sin_modelo_aprueba_y_escribe_el_reporte(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = _script().main(["--sin-modelo", "--escenario", "E7", "--salida", str(tmp_path)])
    salida = capsys.readouterr().out
    assert codigo == 0
    assert "✅ E7 guion malo: falla en «sin_herramientas»" in salida
    assert len(list(tmp_path.glob("*-prompt-v*.md"))) == 1
    assert len(list(tmp_path.glob("*-prompt-v*.json"))) == 1
