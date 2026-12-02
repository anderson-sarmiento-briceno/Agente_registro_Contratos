"""Pruebas de la lectura de datos/: con los datos reales y con copias rotas a propósito."""

import csv
import hashlib
import importlib.util
import io
import json
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.lectura import (
    Problema,
    leer_buzon,
    leer_comerciales,
    leer_maestro,
    validar_insumos,
)
from registro_contratos.dominio.modelos import COLUMNAS_MAESTRO

BUZON = Path("datos/buzon")
MAESTRO = Path("datos/maestro-contratos.csv")
COMERCIALES = Path("datos/comerciales.json")


def _cargar_script(nombre: str) -> ModuleType:
    ruta = RAIZ_PROYECTO / "scripts" / f"{nombre}.py"
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _mensajes(problemas: Sequence[Problema]) -> str:
    """Todos los mensajes unidos, para buscar en ellos con `in`."""
    return " | ".join(p.mensaje for p in problemas)


def _reemplazar(ruta: Path, viejo: str, nuevo: str) -> None:
    """Cambia un texto en un archivo de la COPIA temporal (nunca en datos/)."""
    texto = ruta.read_bytes().decode("utf-8")
    assert viejo in texto, f"la prueba espera encontrar «{viejo}» en {ruta.name}"
    ruta.write_bytes(texto.replace(viejo, nuevo, 1).encode("utf-8"))


# --- Datos reales -------------------------------------------------------------------
def test_datos_de_ejemplo_sin_errores_ni_sugerencias() -> None:
    resumen = validar_insumos(RAIZ_PROYECTO)
    assert resumen.errores == []
    assert resumen.sugerencias == []
    assert (resumen.correos, resumen.filas_maestro, resumen.comerciales) == (6, 8, 3)


def test_buzon_en_orden_y_con_sus_adjuntos() -> None:
    correos = leer_buzon(RAIZ_PROYECTO).datos
    assert [c.id for c in correos] == [f"msg-00{n}" for n in range(1, 7)]
    assert correos[2].adjuntos == ["otrosi.txt"]
    assert correos[4].adjuntos == ["cotizacion.txt"]


def test_maestro_se_reescribe_identico() -> None:
    # Leer y volver a escribir el maestro no cambia ni un carácter (no se pierde nada).
    filas = leer_maestro(RAIZ_PROYECTO).datos
    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\n")
    escritor.writerow(COLUMNAS_MAESTRO)
    for fila in filas:
        valores = fila.a_csv()
        escritor.writerow([valores[c] for c in COLUMNAS_MAESTRO])
    original = (RAIZ_PROYECTO / MAESTRO).read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert salida.getvalue() == original


def test_validar_no_modifica_datos() -> None:
    def huella() -> dict[str, str]:
        carpeta = RAIZ_PROYECTO / "datos"
        return {
            p.relative_to(carpeta).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(carpeta.rglob("*"))
            if p.is_file()
        }

    antes = huella()
    validar_insumos(RAIZ_PROYECTO)
    assert huella() == antes


# --- Maestro roto -------------------------------------------------------------------
def test_id_repetido_es_error_con_las_dos_lineas(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, "CT-2026-004,", "CT-2026-002,")
    lectura = leer_maestro(raiz_copia)
    assert "el id_contrato CT-2026-002 está repetido (líneas 3 y 4)" in _mensajes(
        list(lectura.errores)
    )
    assert len(lectura.datos) == 7  # las demás filas sí se leen


def test_encabezado_equivocado_es_error(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, "nit_cliente", "nit")
    mensaje = _mensajes(list(leer_maestro(raiz_copia).errores))
    assert "faltan: nit_cliente" in mensaje
    assert "sobran: nit" in mensaje


def test_fila_con_columnas_de_menos_es_error(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, ",2025-07-03,migracion", ",2025-07-03")
    assert "la línea 2 tiene 15 columnas" in _mensajes(list(leer_maestro(raiz_copia).errores))


def test_valor_con_separadores_en_el_maestro_dice_la_linea(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, ",420000000,", ",420.000.000,")
    mensaje = _mensajes(list(leer_maestro(raiz_copia).errores))
    assert "línea 2, valor: el valor «420.000.000» debe ser un número" in mensaje


def test_comercial_desconocido_es_solo_sugerencia(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, "Andrés Molina Pardo", "Pedro Nadie")
    resumen = validar_insumos(raiz_copia)
    assert resumen.errores == []
    assert "«Pedro Nadie» no está en datos/comerciales.json" in _mensajes(
        list(resumen.sugerencias)
    )


def test_ruta_fuera_de_la_estructura_es_sugerencia(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / MAESTRO, "Contratos/2025/industrias-delta/", "Contratos/2024/x/")
    resumen = validar_insumos(raiz_copia)
    assert resumen.errores == []
    assert "CT-2025-018: la ruta" in _mensajes(list(resumen.sugerencias))


# --- Buzón roto ---------------------------------------------------------------------
def test_adjunto_que_no_existe_es_error_y_el_lote_sigue(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-002" / "contrato.txt").unlink()
    lectura = leer_buzon(raiz_copia)
    assert [p.archivo for p in lectura.errores] == ["datos/buzon/msg-002/contrato.txt"]
    assert "no existe" in _mensajes(list(lectura.errores))
    assert len(lectura.datos) == 6  # el correo se lee igual; se rechazará después (RN4)


def test_correo_json_roto_no_tumba_el_lote(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-003" / "correo.json").write_bytes(b'{"id": "msg-003",')
    lectura = leer_buzon(raiz_copia)
    assert "no es un JSON válido" in _mensajes(list(lectura.errores))
    assert [c.id for c in lectura.datos] == ["msg-001", "msg-002", "msg-004", "msg-005", "msg-006"]


def test_id_distinto_a_la_carpeta_es_error(raiz_copia: Path) -> None:
    _reemplazar(raiz_copia / BUZON / "msg-004" / "correo.json", '"msg-004"', '"msg-044"')
    assert "no coincide con el nombre de su carpeta" in _mensajes(
        list(leer_buzon(raiz_copia).errores)
    )


def test_adjunto_vacio_es_error(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-005" / "cotizacion.txt").write_bytes(b"  \n")
    assert "el adjunto está vacío" in _mensajes(list(leer_buzon(raiz_copia).errores))


def test_adjunto_que_no_es_utf8_es_error(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-001" / "contrato.txt").write_bytes("año".encode("latin-1"))
    assert "no está en UTF-8" in _mensajes(list(leer_buzon(raiz_copia).errores))


def test_archivo_no_mencionado_es_sugerencia(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-001" / "notas.txt").write_bytes(b"hola")
    lectura = leer_buzon(raiz_copia)
    assert lectura.errores == []
    assert [p.archivo for p in lectura.sugerencias] == ["datos/buzon/msg-001/notas.txt"]


# --- Comerciales rotos --------------------------------------------------------------
def test_correo_de_comercial_repetido_es_error(raiz_copia: Path) -> None:
    ruta = raiz_copia / COMERCIALES
    comerciales = json.loads(ruta.read_bytes())
    comerciales[2]["email"] = comerciales[0]["email"].upper()
    ruta.write_bytes(json.dumps(comerciales).encode("utf-8"))
    lectura = leer_comerciales(raiz_copia)
    assert "está repetido (comerciales #1 y #3)" in _mensajes(list(lectura.errores))
    assert len(lectura.datos) == 2


def test_comerciales_que_no_es_lista_es_error(raiz_copia: Path) -> None:
    (raiz_copia / COMERCIALES).write_bytes(b'{"email": "x@y.co"}')
    assert "debe ser una lista" in _mensajes(list(leer_comerciales(raiz_copia).errores))


# --- El script ----------------------------------------------------------------------
def test_script_ok_con_los_datos_reales(capsys: pytest.CaptureFixture[str]) -> None:
    assert _cargar_script("validar_datos").main(RAIZ_PROYECTO) == 0
    assert "Resultado: OK, 0 errores." in capsys.readouterr().out


def test_script_falla_si_hay_errores(raiz_copia: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (raiz_copia / BUZON / "msg-002" / "contrato.txt").unlink()
    assert _cargar_script("validar_datos").main(raiz_copia) == 1
    assert "Resultado: FALLA, 1 error(es)." in capsys.readouterr().out


def test_script_no_falla_por_sugerencias(raiz_copia: Path) -> None:
    (raiz_copia / BUZON / "msg-001" / "notas.txt").write_bytes(b"hola")
    assert _cargar_script("validar_datos").main(raiz_copia) == 0
