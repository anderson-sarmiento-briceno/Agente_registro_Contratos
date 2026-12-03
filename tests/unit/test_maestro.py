"""Pruebas de la escritura del maestro, el archivo y el historial (HU-5, Paso 8)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.clasificacion import Diferencia, Revision
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido, campo
from registro_contratos.dominio.lectura import leer_maestro
from registro_contratos.dominio.maestro import (
    AccionRegistro,
    EntradaHistorial,
    RegistroInvalido,
    agregar_al_historial,
    archivar,
    cambios_entre,
    escribir_maestro,
    estado_poliza_actualizado,
    fila_actualizada,
    fila_nueva,
    recortar_objeto,
    ruta_documento_al_lado,
)
from registro_contratos.dominio.modelos import FilaMaestro

ORIGINAL = RAIZ_PROYECTO / "datos" / "maestro-contratos.csv"


@pytest.fixture(scope="module")
def maestro() -> dict[str, FilaMaestro]:
    return {fila.id_contrato: fila for fila in leer_maestro(RAIZ_PROYECTO).datos}


# --- La copia del maestro (RN6) ------------------------------------------------------
def test_escribir_el_maestro_leido_da_el_mismo_archivo(tmp_path: Path) -> None:
    # Leer y volver a escribir no cambia ni un carácter: la copia es fiel al original.
    copia = tmp_path / "maestro-contratos.csv"
    escribir_maestro(copia, leer_maestro(RAIZ_PROYECTO).datos)
    assert copia.read_bytes() == ORIGINAL.read_bytes()


def test_un_objeto_con_comas_se_lee_igual_despues_de_escribirlo(
    tmp_path: Path, maestro: dict[str, FilaMaestro]
) -> None:
    fila = maestro["CT-2026-012"].model_copy(
        update={"id_contrato": "CT-2026-099", "objeto": 'Soporte, "mesa" y redes'}
    )
    copia = tmp_path / "maestro-contratos.csv"
    escribir_maestro(copia, [*maestro.values(), fila])
    releida = leer_maestro(RAIZ_PROYECTO, copia)
    assert releida.errores == []
    assert releida.datos[-1].objeto == 'Soporte, "mesa" y redes'


# --- La fila nueva -------------------------------------------------------------------
def test_objeto_corto_no_se_toca() -> None:
    assert recortar_objeto("Mesa de servicio\n  TI") == ("Mesa de servicio TI", False)


def test_objeto_largo_se_corta_en_una_palabra_completa() -> None:
    texto = "palabra " * 40  # 320 caracteres
    recortado, se_corto = recortar_objeto(texto)
    assert se_corto and len(recortado) <= 200
    assert recortado.endswith("palabra…")


def test_fila_nueva_con_y_sin_poliza() -> None:
    contrato = _contrato_minimo()
    fila, avisos = fila_nueva(
        contrato, comercial=None, ruta_documento="Contratos/2026/x/CT-2026-050.txt", hoy=HOY
    )
    assert (fila.estado_poliza, fila.comercial, fila.fuente) == ("pendiente", "", "buzon")
    assert fila.fecha_registro == HOY and avisos == []

    sin_poliza = contrato.model_copy(
        update={
            "requiere_poliza": campo(False, "sin_mencion_de_poliza"),
            "tipo_poliza": campo([], "sin_mencion_de_poliza"),
        }
    )
    fila, _ = fila_nueva(sin_poliza, comercial="Laura", ruta_documento="a/b.txt", hoy=HOY)
    assert fila.estado_poliza == "no_aplica"


def test_fila_nueva_con_objeto_largo_avisa() -> None:
    contrato = _contrato_minimo().model_copy(
        update={"objeto": campo("objeto " * 50, "clausula_objeto")}
    )
    fila, avisos = fila_nueva(contrato, comercial=None, ruta_documento="a/b.txt", hoy=HOY)
    assert len(fila.objeto) <= 200
    assert avisos[0].startswith("el objeto tenía más de 200 caracteres")


def test_fila_nueva_que_el_maestro_rechazaria_no_se_crea() -> None:
    # Requiere póliza, pero no dice de qué tipo: el maestro no lo acepta.
    contrato = _contrato_minimo().model_copy(
        update={"tipo_poliza": campo([], "clausula_garantias")}
    )
    with pytest.raises(RegistroInvalido, match="tipo_poliza está vacío"):
        fila_nueva(contrato, comercial=None, ruta_documento="a/b.txt", hoy=HOY)


def test_fila_nueva_sin_un_campo_no_se_inventa() -> None:
    contrato = _contrato_minimo().model_copy(update={"moneda": campo(None, "no_encontrado")})
    with pytest.raises(RegistroInvalido, match="falta el campo moneda"):
        fila_nueva(contrato, comercial=None, ruta_documento="a/b.txt", hoy=HOY)


# --- La fila actualizada y la póliza (RN2, RN9) --------------------------------------
def test_actualizar_cambia_solo_lo_diferente(maestro: dict[str, FilaMaestro]) -> None:
    antes = maestro["CT-2026-012"]
    despues = fila_actualizada(antes, [Diferencia(campo="valor", antes="210000000", ahora="1")])
    assert [d.campo for d in cambios_entre(antes, despues)] == ["valor"]
    assert despues.fecha_registro == antes.fecha_registro  # la fila se registró ese día


def test_ampliar_el_plazo_con_poliza_la_deja_pendiente(maestro: dict[str, FilaMaestro]) -> None:
    antes = maestro["CT-2026-011"]  # vigente, con póliza
    despues = fila_actualizada(
        antes, [Diferencia(campo="fecha_fin", antes="2027-05-01", ahora="2027-11-01")]
    )
    assert despues.estado_poliza == "pendiente"
    assert despues.ruta_sharepoint == antes.ruta_sharepoint  # sigue el contrato (D6)


@pytest.mark.parametrize(
    ("id_contrato", "requiere", "fin", "esperado"),
    [
        ("CT-2026-011", True, date(2027, 5, 1), "vigente"),  # nada cambia
        ("CT-2026-011", True, date(2027, 4, 1), "vigente"),  # acortar no amplía
        ("CT-2026-011", True, date(2027, 11, 1), "pendiente"),  # RN9
        ("CT-2026-011", False, date(2027, 5, 1), "no_aplica"),  # ya no requiere
        ("CT-2026-012", True, date(2026, 11, 14), "pendiente"),  # ahora sí requiere
    ],
)
def test_estado_de_la_poliza(
    maestro: dict[str, FilaMaestro], id_contrato: str, requiere: bool, fin: date, esperado: str
) -> None:
    assert estado_poliza_actualizado(maestro[id_contrato], requiere, fin) == esperado


# --- El archivo de documentos (D6) ---------------------------------------------------
def test_el_otrosi_se_archiva_al_lado_del_contrato(maestro: dict[str, FilaMaestro]) -> None:
    otrosi = _contrato_minimo().model_copy(
        update={"tipo_documento": "otrosi", "numero_otrosi": "1"}
    )
    assert ruta_documento_al_lado(maestro["CT-2026-011"], otrosi, ".txt") == (
        "Contratos/2026/minera-los-andes/CT-2026-011_otrosi-1.txt"
    )


def test_un_contrato_que_cambia_se_archiva_con_el_mensaje(
    maestro: dict[str, FilaMaestro],
) -> None:
    assert ruta_documento_al_lado(maestro["CT-2026-012"], _contrato_minimo(), ".txt") == (
        "Contratos/2026/clinica-san-rafael/CT-2026-012_msg-900.txt"
    )


def test_archivar_no_reemplaza_un_documento_distinto(tmp_path: Path) -> None:
    archivar(tmp_path, "Contratos/2026/x/CT-1.txt", b"original")
    archivar(tmp_path, "Contratos/2026/x/CT-1.txt", b"original")  # el mismo: no pasa nada
    with pytest.raises(RegistroInvalido, match="ya hay otro documento archivado"):
        archivar(tmp_path, "Contratos/2026/x/CT-1.txt", b"otro")
    assert (tmp_path / "Contratos/2026/x/CT-1.txt").read_bytes() == b"original"


def test_archivar_no_sale_de_la_carpeta(tmp_path: Path) -> None:
    with pytest.raises(RegistroInvalido, match="se sale de la carpeta"):
        archivar(tmp_path / "sharepoint", "../fuera.txt", b"x")


# --- El historial --------------------------------------------------------------------
def test_el_historial_solo_agrega_lineas(tmp_path: Path) -> None:
    ruta = tmp_path / "historial.jsonl"
    acciones: list[AccionRegistro] = ["insertar", "sin_cambios"]
    for accion in acciones:
        agregar_al_historial(
            ruta,
            EntradaHistorial(
                ts=datetime(2026, 9, 3, 14, 0, tzinfo=UTC),
                fecha=HOY,
                mensaje_id="msg-001",
                id_contrato="CT-1",
                accion=accion,
                revision_sin_resolver=[Revision(campo="pais", motivo="x")],
            ),
        )
    lineas = [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines()]
    assert [linea["accion"] for linea in lineas] == ["insertar", "sin_cambios"]
    assert lineas[0]["ts"] == "2026-09-03T14:00:00Z"


# --- Ayudas --------------------------------------------------------------------------
HOY = date(2026, 9, 3)


def _contrato_minimo() -> ContratoExtraido:
    """Un contrato inventado con todo limpio, para probar las piezas por separado."""
    return ContratoExtraido(
        mensaje_id="msg-900",
        adjunto="contrato.txt",
        tipo_documento="contrato",
        fecha_extraccion=HOY,
        id_contrato=campo("CT-2026-050", "encabezado"),
        cliente=campo("Ejemplo S.A.S.", "clausula_partes"),
        nit_cliente=campo("900111222", "clausula_partes"),
        pais=campo("CO", "identificador_y_domicilio"),
        objeto=campo("Soporte de aplicaciones", "clausula_objeto"),
        valor=campo(Decimal("1000"), "clausula_valor"),
        moneda=campo("COP", "clausula_valor"),
        fecha_firma=campo(date(2026, 8, 1), "fecha_explicita"),
        fecha_inicio=campo(date(2026, 8, 1), "fecha_explicita"),
        fecha_fin=campo(date(2027, 7, 31), "fecha_explicita"),
        requiere_poliza=campo(True, "clausula_garantias"),
        tipo_poliza=campo(["cumplimiento"], "clausula_garantias"),
    )
