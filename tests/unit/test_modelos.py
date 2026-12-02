"""Pruebas de los modelos: qué aceptan, qué rechazan y que no pierden información."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from registro_contratos.dominio.modelos import COLUMNAS_MAESTRO, Comercial, Correo, FilaMaestro
from registro_contratos.dominio.validacion import describir_error_validacion

# Una fila del maestro tal como viene en el CSV (todo texto). Cada prueba cambia un campo.
FILA_VALIDA: dict[str, str] = {
    "id_contrato": "CT-2026-009",
    "cliente": "Agroexport Sula S. de R.L.",
    "nit_cliente": "08019995123456",
    "pais": "HN",
    "objeto": "Soporte de plataforma de trazabilidad",
    "valor": "60000",
    "moneda": "USD",
    "fecha_inicio": "2026-04-01",
    "fecha_fin": "2026-09-30",
    "requiere_poliza": "true",
    "tipo_poliza": "cumplimiento;calidad",
    "estado_poliza": "vigente",
    "comercial": "Carlos Ruiz Medina",
    "ruta_sharepoint": "Contratos/2026/agroexport-sula/CT-2026-009.pdf",
    "fecha_registro": "2026-04-06",
    "fuente": "buzon",
}

CORREO_VALIDO: dict[str, object] = {
    "id": "msg-001",
    "de": "lgomez@periferia-ficticia.com",
    "para": "contratos@periferia-ficticia.com",
    "asunto": "Contrato firmado",
    "fecha": "2026-08-04T09:12:00-05:00",
    "cuerpo": "Hola",
    "adjuntos": ["contrato.txt"],
}


def _con(**cambios: str) -> dict[str, str]:
    return {**FILA_VALIDA, **cambios}


def _mensajes(contenido: dict[str, str] | dict[str, object], modelo: type[BaseModel]) -> str:
    """Valida esperando que falle y devuelve los mensajes en español, unidos."""
    with pytest.raises(ValidationError) as error:
        modelo.model_validate(contenido)
    return " | ".join(describir_error_validacion(error.value))


# --- FilaMaestro --------------------------------------------------------------------
def test_fila_valida_convierte_los_tipos() -> None:
    fila = FilaMaestro.model_validate(FILA_VALIDA)
    assert fila.valor == Decimal("60000")
    assert fila.fecha_inicio == date(2026, 4, 1)
    assert fila.requiere_poliza is True
    assert fila.tipo_poliza == ["cumplimiento", "calidad"]
    assert fila.nit_cliente == "08019995123456"  # conserva el cero a la izquierda


def test_fila_vuelve_al_csv_sin_cambios() -> None:
    assert FilaMaestro.model_validate(FILA_VALIDA).a_csv() == FILA_VALIDA


def test_valor_con_decimales_se_conserva_exacto() -> None:
    fila = FilaMaestro.model_validate(_con(valor="120000.00"))
    assert fila.a_csv()["valor"] == "120000.00"


def test_columnas_coinciden_con_el_modelo() -> None:
    assert tuple(FilaMaestro.model_fields) == COLUMNAS_MAESTRO


@pytest.mark.parametrize("valor", ["265.000.000", "120,000.00", "1e5", "$100", ""])
def test_valor_con_separadores_o_simbolos_es_error(valor: str) -> None:
    assert "sin separadores" in _mensajes(_con(valor=valor), FilaMaestro)


def test_valor_negativo_es_error() -> None:
    # "-5" no cumple el patrón de número sin separadores, así que también se rechaza.
    assert "valor" in _mensajes(_con(valor="-5"), FilaMaestro)


@pytest.mark.parametrize("fecha", ["01/07/2025", "2025-7-1", "2025-07-01T00:00:00"])
def test_fecha_con_otro_formato_es_error(fecha: str) -> None:
    assert "AAAA-MM-DD" in _mensajes(_con(fecha_inicio=fecha), FilaMaestro)


def test_fecha_que_no_existe_es_error() -> None:
    assert "no es una fecha válida" in _mensajes(_con(fecha_fin="2026-02-30"), FilaMaestro)


def test_fecha_fin_antes_del_inicio_es_error() -> None:
    mensaje = _mensajes(_con(fecha_fin="2026-03-01"), FilaMaestro)
    assert "anterior a fecha_inicio" in mensaje


@pytest.mark.parametrize("texto", ["sí", "True", "1", ""])
def test_booleano_solo_true_o_false(texto: str) -> None:
    assert "debe ser true o false" in _mensajes(_con(requiere_poliza=texto), FilaMaestro)


def test_pais_desconocido_es_error() -> None:
    assert "«MX» no es un valor permitido" in _mensajes(_con(pais="MX"), FilaMaestro)


def test_moneda_desconocida_es_error() -> None:
    assert "moneda" in _mensajes(_con(moneda="EUR"), FilaMaestro)


def test_tipo_de_poliza_desconocido_es_error() -> None:
    assert "tipo_poliza" in _mensajes(_con(tipo_poliza="cumplimiento;vida"), FilaMaestro)


def test_nit_con_puntos_es_error() -> None:
    assert "nit_cliente" in _mensajes(_con(nit_cliente="890.900.111-4"), FilaMaestro)


def test_objeto_de_mas_de_200_caracteres_es_error() -> None:
    assert "el máximo es 200" in _mensajes(_con(objeto="x" * 201), FilaMaestro)


def test_poliza_requerida_sin_tipo_es_error() -> None:
    assert "tipo_poliza está vacío" in _mensajes(_con(tipo_poliza=""), FilaMaestro)


def test_sin_poliza_con_estado_vigente_es_error() -> None:
    mensaje = _mensajes(
        _con(requiere_poliza="false", tipo_poliza="", estado_poliza="vigente"), FilaMaestro
    )
    assert "debe ser no_aplica" in mensaje


def test_sin_poliza_bien_escrito_es_valido() -> None:
    fila = FilaMaestro.model_validate(
        _con(requiere_poliza="false", tipo_poliza="", estado_poliza="no_aplica")
    )
    assert fila.tipo_poliza == []


def test_comercial_vacio_es_valido() -> None:
    # RN10: un remitente no registrado deja el comercial vacío; no es un error.
    assert FilaMaestro.model_validate(_con(comercial="")).comercial == ""


@pytest.mark.parametrize(
    "ruta", ["/Contratos/x.pdf", "C:/Contratos/x.pdf", "Contratos\\x.pdf", "Contratos/../x.pdf"]
)
def test_ruta_que_se_sale_es_error(ruta: str) -> None:
    assert "debe ser relativa" in _mensajes(_con(ruta_sharepoint=ruta), FilaMaestro)


def test_columna_de_mas_es_error() -> None:
    contenido = {**FILA_VALIDA, "observaciones": "x"}
    assert "no está en el esquema" in _mensajes(contenido, FilaMaestro)


# --- Correo y Comercial -------------------------------------------------------------
def test_correo_valido() -> None:
    correo = Correo.model_validate(CORREO_VALIDO)
    assert correo.adjuntos == ["contrato.txt"]
    assert correo.fecha.utcoffset() is not None


def test_correo_sin_adjuntos_es_valido() -> None:
    # Se lee bien; luego se rechaza por no traer contrato (RN4).
    assert Correo.model_validate({**CORREO_VALIDO, "adjuntos": []}).adjuntos == []


@pytest.mark.parametrize("adjunto", ["../maestro-contratos.csv", "sub/contrato.txt", "..", ""])
def test_adjunto_que_es_una_ruta_es_error(adjunto: str) -> None:
    contenido = {**CORREO_VALIDO, "adjuntos": [adjunto]}
    assert "debe ser un nombre de archivo" in _mensajes(contenido, Correo)


def test_fecha_del_correo_sin_zona_horaria_es_error() -> None:
    contenido = {**CORREO_VALIDO, "fecha": "2026-08-04T09:12:00"}
    assert "zona horaria" in _mensajes(contenido, Correo)


def test_id_de_correo_con_mayusculas_es_error() -> None:
    assert "id" in _mensajes({**CORREO_VALIDO, "id": "MSG 1"}, Correo)


def test_comercial_con_correo_mal_escrito_es_error() -> None:
    contenido: dict[str, object] = {"email": "lgomez", "nombre": "Laura", "region": "Colombia"}
    assert "email" in _mensajes(contenido, Comercial)
