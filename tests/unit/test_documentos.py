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
