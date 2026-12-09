"""Pruebas de las piezas de la extracción (Paso 6): confianza, fechas, cifras, partes y
pólizas. Cada regla de la sección 9.2 del plan tiene al menos una prueba aquí."""

from datetime import date
from decimal import Decimal
from typing import get_args

import pytest
from pydantic import ValidationError

from registro_contratos.dominio.extraccion.confianza import (
    CONFIANZA_POR_METODO,
    CampoExtraido,
    Metodo,
    campo,
    no_encontrado,
)
from registro_contratos.dominio.extraccion.fechas import (
    FechaInvalida,
    fechas_en,
    fin_por_meses,
    mes_sin_dia,
    meses_de_plazo,
)
from registro_contratos.dominio.extraccion.partes import leer_partes, limpiar_identificador
from registro_contratos.dominio.extraccion.polizas import leer_polizas
from registro_contratos.dominio.extraccion.valores import (
    CifraInvalida,
    MonedaDesconocida,
    cifra_y_codigo,
    es_valor_indeterminado,
    leer_cifra,
)
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.dominio.texto import normalizar


# --- Confianza -----------------------------------------------------------------------
def test_la_tabla_y_la_lista_de_metodos_coinciden() -> None:
    # Si alguien agrega un método en un lado y lo olvida en el otro, esta prueba falla.
    assert set(CONFIANZA_POR_METODO) == set(get_args(Metodo))


def test_la_confianza_la_pone_la_tabla() -> None:
    assert campo("CT-1", "encabezado").confianza == 1.0
    assert campo(True, "poliza_condicional").confianza == 0.7


def test_no_se_puede_inventar_una_confianza() -> None:
    with pytest.raises(ValidationError, match=r"la confianza de firmas debe ser 0\.7"):
        CampoExtraido[str](valor="X", confianza=0.99, metodo="firmas")


def test_un_campo_vacio_tiene_confianza_cero() -> None:
    vacio: CampoExtraido[str] = no_encontrado("no está")
    assert (vacio.valor, vacio.confianza, vacio.metodo) == (None, 0.0, "no_encontrado")
    with pytest.raises(ValidationError, match="un campo vacío"):
        CampoExtraido[str](valor=None, confianza=0.95, metodo="clausula_partes")


# --- Fechas --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("texto", "esperada"),
    [
        ("quince (15) de agosto de 2026", date(2026, 8, 15)),
        ("a los doce (12) días del mes de agosto de 2026", date(2026, 8, 12)),
        ("15 de agosto de 2026", date(2026, 8, 15)),
        ("primero (1) de setiembre de 2026", date(2026, 9, 1)),  # así se escribe en Perú
        ("diez (10) de marzo del año 2027", date(2027, 3, 10)),
        ("desde el 1° de septiembre de 2026", date(2026, 9, 1)),  # piloto msg-101 (D141)
        ("desde el 1º de septiembre de 2026", date(2026, 9, 1)),  # «º» ordinal
    ],
)
def test_fechas_en_palabras(texto: str, esperada: date) -> None:
    assert [f.fecha for f in fechas_en(normalizar(texto))] == [esperada]


def test_manda_el_numero_entre_parentesis() -> None:
    # "quince" en letras, pero (16) en número: se lee 16, como dice la cifra.
    assert fechas_en(normalizar("quince (16) de agosto de 2026"))[0].fecha == date(2026, 8, 16)


def test_una_fecha_que_no_existe_es_un_error() -> None:
    with pytest.raises(FechaInvalida, match="«30 de febrero de 2026» no existe"):
        fechas_en(normalizar("treinta (30) de febrero de 2026"))


def test_palabras_que_no_son_mes_se_ignoran() -> None:
    assert fechas_en(normalizar("5 de todos de 2026")) == []


def test_mes_sin_dia_da_el_dia_uno() -> None:
    assert mes_sin_dia(normalizar("en el mes de agosto de 2026")) == date(2026, 8, 1)
    assert mes_sin_dia(normalizar("en agosto")) is None


def test_meses_de_plazo() -> None:
    assert meses_de_plazo(normalizar("doce (12) meses contados")) == 12
    assert meses_de_plazo(normalizar("por 6 meses")) == 6
    assert meses_de_plazo(normalizar("treinta (30) días")) is None


@pytest.mark.parametrize(
    ("inicio", "meses", "fin"),
    [
        (date(2026, 8, 15), 12, date(2027, 8, 14)),
        (date(2026, 5, 15), 6, date(2026, 11, 14)),
        (date(2026, 8, 1), 12, date(2027, 7, 31)),
        (date(2026, 11, 1), 2, date(2026, 12, 31)),  # cruza el fin de año
        (date(2026, 1, 31), 1, date(2026, 2, 28)),  # "31 de febrero" no existe
        (date(2028, 1, 31), 1, date(2028, 2, 29)),  # año bisiesto
    ],
)
def test_fin_por_meses(inicio: date, meses: int, fin: date) -> None:
    assert fin_por_meses(inicio, meses) == fin


# --- Cifras y monedas ----------------------------------------------------------------
@pytest.mark.parametrize(
    ("texto", "numero"),
    [
        ("265.000.000", Decimal("265000000")),  # punto de miles
        ("120,000.00", Decimal("120000.00")),  # coma de miles, punto decimal
        ("1.250,50", Decimal("1250.50")),  # punto de miles, coma decimal
        ("120,000", Decimal("120000")),
        ("120000.5", Decimal("120000.5")),
        ("95000", Decimal("95000")),
    ],
)
def test_leer_cifra(texto: str, numero: Decimal) -> None:
    assert leer_cifra(texto) == numero


@pytest.mark.parametrize(
    ("texto", "como_texto"),
    [("120,000.00", "120000"), ("1.250,50", "1250.50"), ("190000.0", "190000")],
)
def test_la_cifra_queda_sin_decimales_en_cero(texto: str, como_texto: str) -> None:
    # D141: así se escribe en el maestro, igual que el resto de las filas ("520000").
    assert str(leer_cifra(texto)) == como_texto


@pytest.mark.parametrize("texto", ["26.50.000", "1.2345,00"])
def test_cifra_con_separadores_mal_puestos(texto: str) -> None:
    with pytest.raises(CifraInvalida, match="separadores de miles mal puestos"):
        leer_cifra(texto)


def test_cifra_y_codigo(reglas: Reglas) -> None:
    assert cifra_y_codigo(normalizar("PESOS (COP $265.000.000)"), reglas) == (
        Decimal("265000000"),
        "COP",
    )
    assert cifra_y_codigo(normalizar("pesos ($210.000.000)"), reglas) == (
        Decimal("210000000"),
        None,
    )
    assert cifra_y_codigo(normalizar("sin cifra"), reglas) is None


def test_moneda_que_no_esta_en_las_reglas(reglas: Reglas) -> None:
    with pytest.raises(MonedaDesconocida, match="«EUR» no es una de las permitidas"):
        cifra_y_codigo(normalizar("(EUR 10.000)"), reglas)


def test_valor_indeterminado() -> None:
    assert es_valor_indeterminado(normalizar("no tiene un valor determinado"))
    assert es_valor_indeterminado(normalizar("servicios por demanda"))
    assert not es_valor_indeterminado(normalizar("el valor total es de"))


# --- Partes --------------------------------------------------------------------------
def test_limpiar_identificador() -> None:
    assert limpiar_identificador("890.900.111-4") == "890900111"
    assert limpiar_identificador("1790012345001") == "1790012345001"


def _contrato(primera: str, segunda: str) -> str:
    return f"CONTRATO No. X-1\n\nEntre los suscritos, {primera}, y {segunda}, se celebra.\n"


EMPRESA = "PERIFERIA IT GROUP S.A.S., identificada con NIT 900.123.456-7, con domicilio en Medellín"


def test_el_cliente_es_la_parte_que_no_es_la_empresa(reglas: Reglas) -> None:
    # Aquí el cliente va SEGUNDO: igual se reconoce por el NIT.
    cliente = "ACME S.A., identificada con RUC 20512345678, con domicilio en Lima, Perú"
    partes = leer_partes(_contrato(EMPRESA, cliente), reglas)
    assert partes.cliente.valor == "ACME S.A."
    assert partes.nit_cliente.valor == "20512345678"
    assert (partes.pais.valor, partes.pais.metodo) == ("PE", "identificador_y_domicilio")


def test_pais_solo_por_identificador(reglas: Reglas) -> None:
    cliente = "ACME S.A., identificada con NIT 800.111.222-1"
    partes = leer_partes(_contrato(cliente, EMPRESA), reglas)
    assert (partes.pais.valor, partes.pais.confianza) == ("CO", 0.85)


def test_pais_en_conflicto_va_a_revision(reglas: Reglas) -> None:
    # NIT de 9 dígitos (Colombia), pero domicilio en Quito (Ecuador).
    cliente = "ACME S.A., identificada con NIT 800.111.222-1, con domicilio en Quito"
    partes = leer_partes(_contrato(cliente, EMPRESA), reglas)
    assert (partes.pais.valor, partes.pais.metodo) == ("CO", "pais_en_conflicto")
    assert partes.pais.confianza < reglas.umbral_revision


def test_sin_clausula_de_partes_el_cliente_sale_de_las_firmas(reglas: Reglas) -> None:
    texto = (
        "CONTRATO No. X-1\n\nPRIMERA. OBJETO. Algo.\n\nSe firma en Cali.\n\n"
        "Ana Pérez Gil                Roberto Andrade Salazar\n"
        "Acme Andina S.A.S.           Periferia IT Group S.A.S.\n"
    )
    partes = leer_partes(texto, reglas)
    assert (partes.cliente.valor, partes.cliente.metodo) == ("Acme Andina S.A.S.", "firmas")
    assert partes.nit_cliente.valor is None and partes.nit_cliente.confianza == 0


def test_los_representantes_se_recogen_aparte(reglas: Reglas) -> None:
    cliente = (
        "ACME S.A., identificada con NIT 800.111.222-1, "
        "representada legalmente por Ana Pérez Gil"
    )
    partes = leer_partes(_contrato(cliente, EMPRESA), reglas)
    assert partes.representantes == ["Ana Pérez Gil"]
    assert partes.cliente.valor == "ACME S.A."


# --- Pólizas -------------------------------------------------------------------------
GARANTIAS = "SEXTA. GARANTÍAS. EL CONTRATISTA constituirá una póliza de cumplimiento y de calidad."


def test_poliza_con_sus_tipos(reglas: Reglas) -> None:
    polizas = leer_polizas(GARANTIAS, reglas, "")
    assert (polizas.requiere_poliza.valor, polizas.requiere_poliza.confianza) == (True, 0.9)
    assert polizas.tipo_poliza.valor == ["cumplimiento", "calidad"]


def test_sin_mencion_no_requiere_poliza(reglas: Reglas) -> None:
    polizas = leer_polizas("PRIMERA. OBJETO. Soporte de calidad.", reglas, "")
    assert (polizas.requiere_poliza.valor, polizas.requiere_poliza.confianza) == (False, 0.85)
    assert polizas.tipo_poliza.valor == []  # "calidad" fuera de una póliza no cuenta


def test_poliza_condicional_va_a_revision(reglas: Reglas) -> None:
    texto = "CUARTA. GARANTÍAS. Para cada orden cuyo valor supere X, póliza de cumplimiento."
    polizas = leer_polizas(texto, reglas, "")
    assert polizas.requiere_poliza.metodo == "poliza_condicional"
    assert polizas.requiere_poliza.confianza < reglas.umbral_revision


def test_el_correo_no_cambia_el_valor_pero_lo_pone_en_duda(reglas: Reglas) -> None:
    polizas = leer_polizas(GARANTIAS, reglas, "Este no pide póliza. Saludos.")
    assert polizas.requiere_poliza.valor is True  # manda el contrato
    assert polizas.requiere_poliza.metodo == "poliza_en_conflicto_con_correo"


def test_correo_que_pide_poliza_y_contrato_sin_garantias(reglas: Reglas) -> None:
    polizas = leer_polizas("PRIMERA. OBJETO. Algo.", reglas, "Requiere póliza de cumplimiento")
    assert polizas.requiere_poliza.valor is False
    assert polizas.requiere_poliza.confianza == 0.5


def test_correo_que_coincide_no_cambia_nada(reglas: Reglas) -> None:
    polizas = leer_polizas(GARANTIAS, reglas, "Requiere póliza de cumplimiento, favor gestionar")
    assert polizas.requiere_poliza.metodo == "clausula_garantias"
