"""Pruebas de la detección del tipo de documento por su contenido."""

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.documentos import Deteccion, detectar_documento
from registro_contratos.dominio.reglas import cargar_reglas, ruta_reglas
from registro_contratos.dominio.texto import normalizar

BUZON = RAIZ_PROYECTO / "datos" / "buzon"
# Las siglas reales de config/reglas.yaml: NIT, RUC y RTN.
SIGLAS = cargar_reglas(ruta_reglas(RAIZ_PROYECTO)).siglas_identificador

# Partes bien escritas, reutilizadas en los textos inventados de las pruebas.
PARTES = (
    "Entre ACME S.A.S., identificada con NIT 800.111.222-3, y PERIFERIA IT GROUP S.A.S., "
    "identificada con NIT 900.123.456-7, se celebra el presente contrato."
)


def _detectar(texto: str) -> Deteccion:
    return detectar_documento(texto, SIGLAS)


def _texto(mensaje: str, adjunto: str) -> str:
    return (BUZON / mensaje / adjunto).read_bytes().decode("utf-8")


def test_normalizar_quita_tildes_y_pasa_a_mayusculas() -> None:
    assert normalizar("Otrosí No. 1 — Prestación") == "OTROSI NO. 1 — PRESTACION"


def test_las_siglas_vienen_de_las_reglas() -> None:
    assert SIGLAS == ["NIT", "RUC", "RTN"]


@pytest.mark.parametrize(
    ("mensaje", "adjunto", "tipo"),
    [
        ("msg-001", "contrato.txt", "contrato"),
        ("msg-002", "contrato.txt", "contrato"),
        ("msg-003", "otrosi.txt", "otrosi"),
        ("msg-004", "contrato.txt", "contrato"),
        ("msg-005", "cotizacion.txt", "otro"),
        ("msg-006", "contrato.txt", "contrato"),  # contrato marco: "Entre … NIT" sin "identificada"
    ],
)
def test_los_seis_adjuntos_de_ejemplo(mensaje: str, adjunto: str, tipo: str) -> None:
    assert _detectar(_texto(mensaje, adjunto)).tipo == tipo


def test_la_cotizacion_explica_por_que_no_es_contrato() -> None:
    deteccion = _detectar(_texto("msg-005", "cotizacion.txt"))
    assert deteccion.motivo == (
        "no es un contrato ni un otrosí: no tiene encabezado de contrato ni de otrosí; "
        "no identifica a las partes (Entre … con NIT, RUC o RTN)"
    )


def test_el_nombre_del_archivo_no_importa() -> None:
    # Una cotización guardada como "contrato.txt" sigue siendo una cotización: la
    # función recibe solo el texto, nunca el nombre.
    assert _detectar("COTIZACIÓN No. 1\n" + PARTES).tipo == "otro"


def test_encabezado_debajo_de_un_membrete() -> None:
    texto = "Periferia IT Group S.A.S.\nNIT 900.123.456-7\n\nCONTRATO No. X-1\n" + PARTES
    assert _detectar(texto + "\nPRIMERA. OBJETO. Soporte.").tipo == "contrato"


def test_contrato_sin_objeto_no_pasa() -> None:
    deteccion = _detectar("CONTRATO No. X-1\n" + PARTES)
    assert deteccion.tipo == "otro"
    assert deteccion.motivo.endswith("no tiene cláusula de OBJETO")


def test_contrato_con_una_sola_parte_identificada_no_pasa() -> None:
    texto = "CONTRATO No. X-1\nEntre ACME S.A.S., NIT 800.111.222-3, y la empresa.\nOBJETO: x"
    assert _detectar(texto).motivo.endswith(
        "no identifica a las partes (Entre … con NIT, RUC o RTN)"
    )


def test_otrosi_que_no_modifica_nada_no_pasa() -> None:
    deteccion = _detectar("OTROSÍ No. 2\n" + PARTES.replace("contrato", "acuerdo"))
    assert deteccion.tipo == "otro"
    assert deteccion.motivo.endswith("no dice qué contrato modifica")


def test_otrosi_escrito_sin_tilde() -> None:
    texto = "Otrosi No. 2 al contrato No. CT-1\n" + PARTES + " Se modifica el plazo."
    assert _detectar(texto).tipo == "otrosi"


def test_texto_vacio_es_otro() -> None:
    assert _detectar("").tipo == "otro"


def test_una_sigla_nueva_se_reconoce_sin_tocar_el_codigo() -> None:
    # Si reglas.yaml agrega Chile con "RUT", un contrato chileno se reconoce.
    texto = (
        "CONTRATO No. CL-1\nEntre ANDES SpA, RUT 76.123.456-7, y PERIFERIA IT GROUP S.A.S., "
        "NIT 900.123.456-7.\nPRIMERA. OBJETO. Soporte."
    )
    assert _detectar(texto).tipo == "otro"  # con las siglas de hoy, falta una parte
    assert detectar_documento(texto, [*SIGLAS, "RUT"]).tipo == "contrato"


# --- Ajustes del piloto (Paso 22, D141) --------------------------------------------------
CONTRATO_FIRMADO = (
    "CONTRATO No. X-1\n" + PARTES + "\nPRIMERA. OBJETO. Soporte.\n"
    "Para constancia se firma en Cali, a los dos (2) días del mes de agosto de 2026."
)


def test_un_contrato_firmado_sigue_siendo_contrato() -> None:
    assert _detectar(CONTRATO_FIRMADO).tipo == "contrato"


@pytest.mark.parametrize(
    ("marca", "senal"),
    [
        ("BORRADOR - NO FIRMAR\n", "dice «borrador»"),
        ("Versión para revisión\n", "dice «version para revision»"),
    ],
)
def test_un_borrador_no_es_un_contrato(marca: str, senal: str) -> None:
    deteccion = _detectar(marca + CONTRATO_FIRMADO)
    assert deteccion.tipo == "otro"
    assert deteccion.motivo == (
        f"es un borrador sin firmar ({senal}): se debe pedir la versión firmada "
        "(regla de gobierno, punto 4)"
    )


def test_la_firma_en_blanco_no_es_un_contrato() -> None:
    texto = CONTRATO_FIRMADO.replace("a los dos (2) días", "a los ___ días")
    assert "la línea de firma está en blanco" in _detectar(texto).motivo


def test_borrador_en_una_clausula_no_cuenta() -> None:
    # Solo las primeras líneas: un contrato firmado puede hablar del "borrador del informe".
    texto = CONTRATO_FIRMADO.replace("Soporte.", "Soporte y revisión del borrador del informe.")
    assert _detectar(texto).tipo == "contrato"


def test_borrador_en_la_linea_del_titulo_cuenta() -> None:
    texto = CONTRATO_FIRMADO.replace("CONTRATO No. X-1", "CONTRATO No. X-1 (BORRADOR)")
    assert "borrador sin firmar" in _detectar(texto).motivo


def test_un_otrosi_borrador_tampoco_pasa() -> None:
    texto = "BORRADOR\nOtrosi No. 2 al contrato No. CT-1\n" + PARTES + " Se modifica el plazo."
    assert "borrador sin firmar" in _detectar(texto).motivo


@pytest.mark.parametrize(
    ("encabezado", "clase"),
    [
        ("Acta de liquidación", " de liquidacion"),
        ("ACTA DE TERMINACIÓN", " de terminacion"),
        ("ACTA", ""),
    ],
)
def test_un_acta_se_nombra_como_acta(encabezado: str, clase: str) -> None:
    deteccion = _detectar(encabezado + "\n" + PARTES)
    assert deteccion.tipo == "otro"
    assert deteccion.motivo.startswith(f"es un acta{clase}, no un contrato ni un otrosí")


def test_el_acta_de_inicio_de_un_contrato_se_procesa() -> None:
    """D145: el acta de inicio que nombra un contrato se compara con el maestro."""
    deteccion = _detectar("ACTA DE INICIO DEL CONTRATO No. CT-1\nEn Cali, el 1 de mayo de 2026.")
    assert deteccion.tipo == "acta_inicio"
    assert deteccion.motivo.startswith("es un acta de inicio")


def test_un_acta_de_inicio_sin_contrato_no_se_procesa() -> None:
    deteccion = _detectar("ACTA DE INICIO\nSe reunieron las partes.")
    assert deteccion.tipo == "otro"
    assert deteccion.motivo.startswith("es un acta de inicio, no un contrato ni un otrosí")


def test_un_identificador_de_otro_pais_se_explica() -> None:
    texto = (
        "CONTRATO No. MX-1\nEntre AZTECA S.A. DE C.V., con RFC GLA120315AB1, y PERIFERIA IT "
        "GROUP S.A.S., NIT 900.123.456-7.\nPRIMERA. OBJETO. Soporte."
    )
    assert _detectar(texto).motivo == (
        "no es un contrato ni un otrosí: identifica a las partes con RFC, un identificador "
        "de un país que no está configurado en reglas.yaml (sección paises)"
    )
    # Si el país se agrega a reglas.yaml con esa sigla, deja de ser "otro país".
    assert "RFC" not in detectar_documento(texto, [*SIGLAS, "RFC"]).motivo
