"""Pruebas del extractor con textos de prueba (casos borde) y de la herramienta
contratos_extraer (HU-2)."""

import json
from datetime import date
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.extraccion.almacen import leer_extraccion
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido
from registro_contratos.dominio.extraccion.extractor import (
    DocumentoVacio,
    extraer_contrato,
    siguiente_id_automatico,
)
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import ExtraerArgs, extraer

HOY = date(2026, 9, 3)
PARTES = (
    "Entre ACME S.A.S., identificada con NIT 800.111.222-1, con domicilio en Cali, y "
    "PERIFERIA IT GROUP S.A.S., identificada con NIT 900.123.456-7, se celebra:"
)


FIRMA = "Se firma en Cali, a los diez (10) días del mes de marzo de 2026."
ENCABEZADO = "CONTRATO DE SERVICIOS No. CT-2026-900"


def _texto(plazo: str, firma: str = FIRMA, encabezado: str = ENCABEZADO) -> str:
    """Un contrato de prueba corto, con el plazo (y si se quiere la firma) que se pida."""
    return (
        f"{encabezado}\n\n{PARTES}\n\n"
        "PRIMERA. OBJETO. Soporte de aplicaciones.\n\n"
        "SEGUNDA. VALOR. Diez millones de pesos (COP $10.000.000).\n\n"
        f"TERCERA. PLAZO. {plazo}\n\n{firma}\n"
    )


def _extraer(texto: str, reglas: Reglas, ids: set[str] | None = None) -> ContratoExtraido:
    return extraer_contrato(
        mensaje_id="msg-x",
        adjunto="contrato.txt",
        texto=texto,
        tipo_documento="contrato",
        cuerpo_correo="",
        reglas=reglas,
        hoy=HOY,
        ids_existentes=ids or set(),
    ).contrato


# --- Extractor: reglas de fechas -----------------------------------------------------
def test_inicio_a_partir_de_la_firma_y_fin_por_meses(reglas: Reglas) -> None:
    contrato = _extraer(_texto("Seis (6) meses a partir de la firma."), reglas)
    assert contrato.fecha_inicio is not None and contrato.fecha_fin is not None
    assert (contrato.fecha_inicio.valor, contrato.fecha_inicio.confianza) == (
        date(2026, 3, 10),
        0.85,
    )
    assert (contrato.fecha_fin.valor, contrato.fecha_fin.metodo) == (
        date(2026, 9, 9),
        "plazo_en_meses",
    )


def test_fechas_que_no_cuadran_con_los_meses_van_a_revision(reglas: Reglas) -> None:
    plazo = (
        "De seis (6) meses, desde el primero (1) de abril de 2026 "
        "hasta el treinta (30) de diciembre de 2026."
    )
    contrato = _extraer(_texto(plazo), reglas)
    assert contrato.fecha_fin is not None
    assert contrato.fecha_fin.metodo == "plazo_no_coincide"
    assert contrato.fecha_fin.valor == date(2026, 12, 30)  # se conserva lo escrito
    assert "fecha_inicio" in contrato.campos_baja_confianza(reglas.umbral_revision)


def test_sin_fecha_de_fin_queda_vacia_y_no_se_inventa(reglas: Reglas) -> None:
    contrato = _extraer(_texto("Desde el primero (1) de abril de 2026."), reglas)
    assert contrato.fecha_fin is not None
    assert (contrato.fecha_fin.valor, contrato.fecha_fin.confianza) == (None, 0.0)


# --- Extractor: número del contrato --------------------------------------------------
def test_sin_numero_se_genera_auto(reglas: Reglas) -> None:
    texto = _texto("Desde el primero (1) de abril de 2026.", encabezado="CONTRATO DE SERVICIOS")
    contrato = _extraer(texto, reglas, {"AUTO-2026-001", "CT-2026-002"})
    assert (contrato.id_contrato.valor, contrato.id_contrato.metodo) == (
        "AUTO-2026-002",
        "generado",
    )


def test_siguiente_id_automatico() -> None:
    assert siguiente_id_automatico(2026, []) == "AUTO-2026-001"
    assert siguiente_id_automatico(2026, ["AUTO-2026-009", "AUTO-2025-020"]) == "AUTO-2026-010"


def test_un_texto_vacio_es_un_error(reglas: Reglas) -> None:
    with pytest.raises(DocumentoVacio):
        _extraer("   \n", reglas)


# --- La herramienta ------------------------------------------------------------------
@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    """Lee los datos REALES (solo lectura) y escribe en una carpeta out/ temporal."""
    return Contexto(raiz=RAIZ_PROYECTO, hoy=HOY, carpeta_out=tmp_path / "out")


def test_guarda_la_extraccion_para_los_pasos_siguientes(ctx: Contexto) -> None:
    resultado = extraer(ExtraerArgs(mensaje_id="msg-006"), ctx)
    assert resultado.ok and resultado.data is not None, resultado.error
    assert resultado.data.guardado_en == "extracciones/msg-006.json"
    assert resultado.data.requiere_revision == [
        "valor",
        "fecha_inicio",
        "fecha_fin",
        "requiere_poliza",
    ]
    guardada = leer_extraccion(ctx.ruta_out("extracciones"), "msg-006")
    assert guardada == resultado.data.contrato  # lo guardado es exactamente lo devuelto


def test_extraer_dos_veces_da_lo_mismo(ctx: Contexto) -> None:
    primera = extraer(ExtraerArgs(mensaje_id="msg-001"), ctx)
    segunda = extraer(ExtraerArgs(mensaje_id="msg-001"), ctx)
    assert primera.data == segunda.data


def test_un_mensaje_sin_contrato_se_rechaza_con_su_motivo(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-005"}, ctx)
    assert not resultado.ok and resultado.error is not None
    assert resultado.error.startswith("el mensaje msg-005 se rechaza (RN4): cotizacion.txt")
    assert not ctx.ruta_out("extracciones", "msg-005.json").exists()


def test_un_mensaje_que_no_existe(ctx: Contexto) -> None:
    resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-999"}, ctx)
    assert resultado.error is not None and resultado.error.startswith("no se pudo leer el mensaje")


@pytest.mark.parametrize("mensaje_id", ["../config", "msg-001/../../x", "MSG-001", ""])
def test_el_id_no_puede_ser_una_ruta(ctx: Contexto, mensaje_id: str) -> None:
    resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": mensaje_id}, ctx)
    assert not resultado.ok


def test_al_modelo_no_le_llegan_texto_ni_representantes(ctx: Contexto) -> None:
    for mensaje_id in ("msg-001", "msg-003", "msg-006"):
        resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": mensaje_id}, ctx)
        texto = json.dumps(resultado.data, ensure_ascii=False)
        for representante in ("Mauricio Salgado", "Jorge Quispe", "Ernesto Villalba", "Roberto"):
            assert representante not in texto
        assert "Para constancia se firma" not in texto  # el texto del contrato no viaja
        assert "favor gestionar" not in texto  # ni el cuerpo del correo


def test_los_representantes_quedan_tapados_en_el_log(ctx: Contexto) -> None:
    REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-001"}, ctx)
    assert "Mauricio Salgado Ríos" in ctx.nombres_sensibles
    log = ctx.ruta_log.read_text(encoding="utf-8")
    assert "Mauricio" not in log
    assert json.loads(log.splitlines()[0])["resumen"] == (
        "contrato CT-2026-015; en revisión: ninguno"
    )


def test_un_error_del_texto_se_explica(raiz_copia: Path) -> None:
    ruta = raiz_copia / "datos/buzon/msg-001/contrato.txt"
    texto = ruta.read_text(encoding="utf-8").replace("(COP $265.000.000)", "(EUR 265.000)")
    ruta.write_text(texto, encoding="utf-8")
    ctx = Contexto(raiz=raiz_copia, hoy=HOY)
    resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-001"}, ctx)
    # «EUR» está en otras_monedas de reglas.yaml (D141): se detecta antes que la cifra.
    assert resultado.error == (
        "contrato.txt de msg-001: la cláusula VALOR habla de «EUR», una moneda que no está "
        "entre las permitidas (COP, USD, PEN, PAB, HNL)"
    )


def test_pesos_mexicanos_no_se_leen_como_cop(raiz_copia: Path) -> None:
    # Piloto (D141): «pesos» es palabra de COP, pero «pesos mexicanos» no son COP. Aunque
    # la cifra no traiga el código, la extracción se detiene con un error claro.
    ruta = raiz_copia / "datos/buzon/msg-001/contrato.txt"
    texto = ruta.read_text(encoding="utf-8").replace(
        "DOSCIENTOS SESENTA Y CINCO MILLONES DE PESOS M/CTE (COP $265.000.000)",
        "UN MILLÓN DE PESOS MEXICANOS ($1.000.000)",
    )
    ruta.write_text(texto, encoding="utf-8")
    ctx = Contexto(raiz=raiz_copia, hoy=HOY)
    resultado = REGISTRO.ejecutar("contratos_extraer", {"mensaje_id": "msg-001"}, ctx)
    assert resultado.ok is False
    assert "«pesos mexicanos»" in (resultado.error or "")


def test_esta_en_el_registro_unico() -> None:
    herramienta = REGISTRO.obtener("contratos_extraer")
    assert herramienta is not None
    propiedades = herramienta.esquema()["properties"]
    assert isinstance(propiedades, dict) and list(propiedades) == ["mensaje_id"]
    assert not herramienta.requiere_confirmacion
