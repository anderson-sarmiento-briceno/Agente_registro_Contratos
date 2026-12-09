"""Pruebas del piloto (Paso 22), sin modelo y sin gastar.

Lo que se fija aquí son las GARANTÍAS que el lote nunca debe romper: O2 (maestro sano),
O3 (nada dudoso sin la analista) y O4 (alertas completas). O1 (clasificaciones correctas)
no se fija: el piloto existe para encontrar lo que falla, y la lista de ajustes está en
B13 de SOLUCION.md. Sí se fija que los mensajes y lo esperado estén completos y en orden.
"""

from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import contexto_de_demo, procesar_buzon
from registro_contratos.dominio.lectura import leer_correo
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.piloto import (
    CARPETA_PILOTO,
    Esperado,
    Medicion,
    cargar_esperado,
    medir,
    preparar_raiz,
    reporte_md,
)

BUZON_PILOTO = RAIZ_PROYECTO / CARPETA_PILOTO / "buzon"


@pytest.fixture(scope="module")
def esperado() -> Esperado:
    return cargar_esperado()


@pytest.fixture(scope="module")
def medicion(tmp_path_factory: pytest.TempPathFactory, esperado: Esperado) -> Medicion:
    """El lote procesado una vez, sin confirmaciones, como scripts/piloto.py."""
    raiz = preparar_raiz(tmp_path_factory.mktemp("piloto") / "raiz")
    base = contexto_de_demo(raiz / "out", esperado.hoy)
    ctx = Contexto(raiz=raiz, hoy=esperado.hoy, carpeta_out=raiz / "out", reloj=base.reloj)
    return medir(ctx, procesar_buzon(ctx), esperado)


def test_cada_mensaje_tiene_su_respuesta_esperada(esperado: Esperado) -> None:
    carpetas = sorted(p.name for p in BUZON_PILOTO.iterdir() if p.is_dir())
    assert carpetas == sorted(esperado.mensajes)
    assert len(carpetas) == 8


@pytest.mark.parametrize("mensaje_id", [f"msg-1{n:02d}" for n in range(1, 9)])
def test_los_correos_del_piloto_se_leen(tmp_path: Path, mensaje_id: str) -> None:
    # Desordenados por dentro, pero con el formato del buzón: un correo roto no mide nada.
    raiz = preparar_raiz(tmp_path / "raiz")
    lectura = leer_correo(raiz, mensaje_id)
    assert lectura.errores == [], lectura.errores


def test_preparar_raiz_empieza_de_cero_y_no_toca_datos(tmp_path: Path) -> None:
    destino = tmp_path / "raiz"
    preparar_raiz(destino)
    (destino / "out").mkdir()
    (destino / "out" / "viejo.txt").write_text("de otra corrida", encoding="utf-8")
    preparar_raiz(destino)
    assert not (destino / "out").exists()  # cada corrida empieza con el maestro original
    assert (destino / "datos" / "buzon" / "msg-101" / "correo.json").exists()
    assert not (destino / "datos" / "buzon" / "msg-001").exists()  # no es el de ejemplo
    assert (destino / "config" / "reglas.yaml").exists()


def test_o2_el_maestro_queda_sano(medicion: Medicion) -> None:
    assert medicion.repetidos == []
    assert medicion.actualizaciones_sin_historial == []


def test_o3_nada_dudoso_se_registra_sin_la_analista(medicion: Medicion) -> None:
    assert medicion.dudosos == 0
    # El contrato de México nunca queda como Colombia ni en pesos colombianos.
    fila = next(f for f in medicion.filas if f.mensaje_id == "msg-106")
    assert fila.prohibidas == []


def test_o4_las_alertas_estan_completas(medicion: Medicion) -> None:
    assert medicion.alertas_faltan == []
    assert medicion.alertas_sobran == []


def test_sin_errores_inesperados(medicion: Medicion) -> None:
    assert medicion.inesperados == []


def test_el_reporte_trae_los_8_mensajes_y_los_4_objetivos(medicion: Medicion) -> None:
    texto = reporte_md(medicion)
    for n in range(1, 9):
        assert f"| msg-1{n:02d} |" in texto
    for objetivo in ("O1", "O2", "O3", "O4"):
        assert f"| {objetivo} " in texto
