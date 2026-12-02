"""Pruebas "golden": la extracción de los 5 documentos contractuales de ejemplo debe dar
EXACTAMENTE estos valores y confianzas. Si un cambio en las reglas de extracción mueve
un solo valor, estas pruebas lo dicen.

Cada fila es (campo, valor esperado, confianza esperada). None en un campo quiere decir
"el documento no trata ese dato" (por ejemplo, un otrosí que no cambia el objeto).
"""

from datetime import date
from decimal import Decimal

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.buzon import documentos_del_mensaje
from registro_contratos.dominio.extraccion.confianza import CampoBase, ContratoExtraido
from registro_contratos.dominio.extraccion.extractor import extraer_contrato
from registro_contratos.dominio.lectura import leer_correo
from registro_contratos.dominio.reglas import Reglas

HOY = date(2026, 9, 3)
Esperado = dict[str, tuple[object, float] | None]

ESPERADOS: dict[str, Esperado] = {
    "msg-001": {
        "id_contrato": ("CT-2026-015", 1.0),
        "cliente": ("Industrias Delta S.A.S.", 0.95),
        "nit_cliente": ("890900111", 0.95),
        "pais": ("CO", 1.0),
        "valor": (Decimal("265000000"), 0.95),
        "moneda": ("COP", 0.95),
        "fecha_firma": (date(2026, 7, 30), 0.95),
        "fecha_inicio": (date(2026, 8, 1), 0.95),
        "fecha_fin": (date(2027, 7, 31), 0.95),
        "requiere_poliza": (True, 0.9),
        "tipo_poliza": (["cumplimiento"], 0.9),
    },
    "msg-002": {
        "id_contrato": ("CT-2026-016", 1.0),
        "cliente": ("Corporación Andina de Servicios S.A.", 0.95),
        "nit_cliente": ("1790012345001", 0.95),
        "pais": ("EC", 1.0),
        "valor": (Decimal("120000.00"), 0.95),
        "moneda": ("USD", 0.95),
        "fecha_firma": (date(2026, 8, 12), 0.95),
        "fecha_inicio": (date(2026, 8, 15), 0.95),
        "fecha_fin": (date(2027, 8, 14), 0.95),  # y cuadra con los "doce (12) meses"
        "requiere_poliza": (False, 0.85),
        "tipo_poliza": ([], 0.85),
    },
    "msg-003": {  # otrosí: solo trae lo que cambia
        "id_contrato": ("CT-2026-011", 1.0),
        "cliente": ("Minera Los Andes S.A.C.", 0.95),
        "nit_cliente": ("20512345678", 0.95),
        "pais": ("PE", 1.0),
        "objeto": None,
        "valor": (Decimal("520000.00"), 0.95),
        "moneda": ("PEN", 0.95),
        "fecha_firma": (date(2026, 8, 20), 0.95),
        "fecha_inicio": None,
        "fecha_fin": (date(2027, 11, 1), 0.95),
        "requiere_poliza": None,
        "tipo_poliza": None,
    },
    "msg-004": {
        "id_contrato": ("CT-2026-012", 1.0),
        "cliente": ("Clínica San Rafael S.A.", 0.95),
        "nit_cliente": ("890903456", 0.95),
        "pais": ("CO", 1.0),
        "valor": (Decimal("210000000"), 0.95),
        "moneda": ("COP", 0.95),
        "fecha_firma": (date(2026, 5, 14), 0.95),
        "fecha_inicio": (date(2026, 5, 15), 0.95),
        "fecha_fin": (date(2026, 11, 14), 0.95),
        "requiere_poliza": (False, 0.85),
    },
    "msg-006": {  # contrato marco: varios campos en revisión
        "id_contrato": ("CM-2026-03", 1.0),
        "cliente": ("Distribuidora Caribe S.A.S.", 0.95),
        "nit_cliente": ("800222333", 0.95),
        "pais": ("CO", 1.0),  # NIT de 9 dígitos y domicilio en Barranquilla
        "valor": (Decimal(0), 0.6),  # "no tiene un valor determinado"
        "moneda": ("COP", 0.85),  # la única moneda que nombra el documento
        "fecha_firma": (date(2026, 8, 1), 0.5),  # "en el mes de agosto de 2026"
        "fecha_inicio": (date(2026, 8, 1), 0.5),  # "a partir de la fecha de su firma"
        "fecha_fin": (date(2027, 7, 31), 0.5),  # firma + 12 meses - 1 día
        "requiere_poliza": (True, 0.7),  # condicional: solo órdenes de más de COP 100 M
        "tipo_poliza": (["cumplimiento"], 0.9),
    },
}

EN_REVISION = {
    "msg-001": [],
    "msg-002": [],
    "msg-003": [],
    "msg-004": [],
    "msg-006": ["valor", "fecha_inicio", "fecha_fin", "requiere_poliza"],
}


def _extraer(mensaje_id: str, reglas: Reglas) -> ContratoExtraido:
    correo = leer_correo(RAIZ_PROYECTO, mensaje_id).datos[0]
    documento = documentos_del_mensaje(RAIZ_PROYECTO, correo, reglas.siglas_identificador)[0][0]
    return extraer_contrato(
        mensaje_id=mensaje_id,
        adjunto=documento.adjunto,
        texto=documento.texto,
        tipo_documento=documento.tipo,
        cuerpo_correo=correo.cuerpo,
        reglas=reglas,
        hoy=HOY,
    ).contrato


@pytest.mark.parametrize("mensaje_id", list(ESPERADOS))
def test_valores_y_confianzas(mensaje_id: str, reglas: Reglas) -> None:
    contrato = _extraer(mensaje_id, reglas)
    for nombre, esperado in ESPERADOS[mensaje_id].items():
        obtenido = getattr(contrato, nombre)
        if esperado is None:
            assert obtenido is None, nombre
            continue
        assert isinstance(obtenido, CampoBase), nombre
        # CampoBase no conoce el tipo del valor: se lee desde el diccionario del campo.
        assert (obtenido.model_dump()["valor"], obtenido.confianza) == esperado, nombre


@pytest.mark.parametrize("mensaje_id", list(EN_REVISION))
def test_campos_en_revision(mensaje_id: str, reglas: Reglas) -> None:
    contrato = _extraer(mensaje_id, reglas)
    assert contrato.campos_baja_confianza(reglas.umbral_revision) == EN_REVISION[mensaje_id]


def test_el_otrosi_guarda_su_numero(reglas: Reglas) -> None:
    contrato = _extraer("msg-003", reglas)
    assert contrato.tipo_documento == "otrosi"
    assert contrato.numero_otrosi == "1"


def test_el_contrato_marco_queda_indeterminado_y_avisa_la_prorroga(reglas: Reglas) -> None:
    contrato = _extraer("msg-006", reglas)
    assert contrato.valor_indeterminado is True
    assert any("prorrogable" in aviso for aviso in contrato.avisos)
    assert contrato.objeto is not None and contrato.objeto.valor is not None
    assert len(contrato.objeto.valor) <= 200  # recortado (sección 9.2)
