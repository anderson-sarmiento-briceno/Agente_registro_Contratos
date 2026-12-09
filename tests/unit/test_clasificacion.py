"""Pruebas de las reglas de clasificación RN1 a RN5 y RN9 (Paso 7).

Los casos se arman a partir de una extracción real (msg-004 o msg-003) cambiando solo
el campo que se quiere probar, y se comparan con el maestro real de datos/."""

from datetime import date
from decimal import Decimal

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.buzon import documentos_del_mensaje
from registro_contratos.dominio.clasificacion import clasificar
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido, campo
from registro_contratos.dominio.extraccion.extractor import extraer_contrato
from registro_contratos.dominio.lectura import leer_correo, leer_maestro
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.dominio.texto import similitud

HOY = date(2026, 9, 3)


@pytest.fixture(scope="module")
def maestro() -> list[FilaMaestro]:
    return leer_maestro(RAIZ_PROYECTO).datos


def _extraccion(mensaje_id: str, reglas: Reglas) -> ContratoExtraido:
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


def _clinica(reglas: Reglas, **cambios: object) -> ContratoExtraido:
    """msg-004 (Clínica San Rafael, ya en el maestro como CT-2026-012) con cambios."""
    return _extraccion("msg-004", reglas).model_copy(update=cambios)


SIN_NUMERO = campo("AUTO-2026-001", "generado")


# --- RN1 · Duplicado -----------------------------------------------------------------
def test_mismo_numero_mismos_valores_es_duplicado(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    validacion = clasificar(_clinica(reglas), maestro, reglas)
    assert validacion.clasificacion == "duplicado"
    assert (validacion.id_contrato_existente, validacion.coincidencia) == (
        "CT-2026-012",
        "id_contrato",
    )
    assert validacion.diferencias == []


def test_reenvio_sin_numero_se_reconoce_por_nit_valor_y_fechas(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    # El mismo contrato, pero sin número en el documento (le tocó un AUTO).
    validacion = clasificar(_clinica(reglas, id_contrato=SIN_NUMERO), maestro, reglas)
    assert validacion.clasificacion == "duplicado"
    assert validacion.coincidencia == "nit_valor_fechas"
    assert validacion.id_contrato_existente == "CT-2026-012"
    assert validacion.requiere_revision == []  # el AUTO no es un conflicto


def test_reenvio_con_otro_numero_es_duplicado_pero_el_numero_va_a_revision(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    contrato = _clinica(reglas, id_contrato=campo("CT-2026-12", "encabezado"))
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "duplicado"
    assert [r.campo for r in validacion.requiere_revision] == ["id_contrato"]
    assert "parece ser el CT-2026-012" in validacion.requiere_revision[0].motivo


# --- RN2 · Actualización -------------------------------------------------------------
def test_mismo_numero_con_otro_valor_es_actualizacion(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    contrato = _clinica(reglas, valor=campo(Decimal("250000000"), "clausula_valor"))
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "actualizacion"
    assert [(d.campo, d.antes, d.ahora) for d in validacion.diferencias] == [
        ("valor", "210000000", "250000000")
    ]
    assert "cambian: valor" in validacion.motivo
    # D141: un contrato (no otrosí) que cambia el valor deja el valor en revisión.
    assert [r.campo for r in validacion.requiere_revision] == ["valor"]
    assert "no es un otrosí" in validacion.requiere_revision[0].motivo


def test_un_contrato_que_cambia_solo_la_fecha_no_va_a_revision(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    # D141 solo toca el valor: otros cambios siguen la RN2 de siempre.
    contrato = _clinica(reglas, fecha_fin=campo(date(2026, 12, 31), "fecha_explicita"))
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "actualizacion"
    assert validacion.requiere_revision == []


def test_mismo_nit_y_objeto_parecido_es_actualizacion(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    # Sin número y con otro valor: solo queda el objeto para reconocerlo.
    contrato = _clinica(
        reglas,
        id_contrato=SIN_NUMERO,
        valor=campo(Decimal("250000000"), "clausula_valor"),
        objeto=campo("Mesa de servicio TI nivel 1 y 2 para usuarios", "clausula_objeto"),
    )
    validacion = clasificar(contrato, maestro, reglas)
    assert (validacion.clasificacion, validacion.coincidencia) == ("actualizacion", "nit_objeto")
    assert validacion.id_contrato_existente == "CT-2026-012"


def test_el_otrosi_es_actualizacion_con_sus_diferencias(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    validacion = clasificar(_extraccion("msg-003", reglas), maestro, reglas)
    assert validacion.clasificacion == "actualizacion"
    assert validacion.motivo == "es el otrosí 1 del CT-2026-011, que está en el maestro (RN2)"
    assert [(d.campo, d.antes, d.ahora) for d in validacion.diferencias] == [
        ("valor", "350000", "520000"),  # «520,000.00» sin decimales en cero (D141)
        ("fecha_fin", "2027-05-01", "2027-11-01"),
    ]


def test_el_otrosi_que_no_cambia_nada_avisa(reglas: Reglas, maestro: list[FilaMaestro]) -> None:
    contrato = _extraccion("msg-003", reglas).model_copy(
        update={
            "valor": campo(Decimal("350000"), "clausula_valor"),
            "fecha_fin": campo(date(2027, 5, 1), "fecha_explicita"),
        }
    )
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "actualizacion"
    assert "el otrosí no cambia ningún campo del maestro" in validacion.avisos


def test_otrosi_de_un_contrato_que_no_esta_se_rechaza(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    contrato = _extraccion("msg-003", reglas).model_copy(
        update={"id_contrato": campo("CT-2026-999", "encabezado")}
    )
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "rechazado"
    assert "CT-2026-999, que no está en el maestro" in validacion.motivo


def test_otrosi_sin_numero_de_un_cliente_con_un_solo_contrato(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    # D141 (piloto msg-104): el otrosí no dice el número, pero el cliente (RUC de Minera
    # Los Andes) tiene un solo contrato en el maestro: es ese.
    contrato = _extraccion("msg-003", reglas).model_copy(update={"id_contrato": SIN_NUMERO})
    validacion = clasificar(contrato, maestro, reglas)
    assert (validacion.clasificacion, validacion.coincidencia) == ("actualizacion", "nit_unico")
    assert validacion.id_contrato_existente == "CT-2026-011"
    assert "el único contrato del cliente" in validacion.motivo
    assert validacion.requiere_revision == []  # el AUTO no es un conflicto


def test_otrosi_sin_numero_de_un_cliente_con_varios_contratos_se_rechaza(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    # Con dos contratos del mismo cliente no se adivina cuál: se pide el número.
    otro = next(f for f in maestro if f.id_contrato == "CT-2026-011")
    con_dos = [*maestro, otro.model_copy(update={"id_contrato": "CT-2026-099"})]
    contrato = _extraccion("msg-003", reglas).model_copy(update={"id_contrato": SIN_NUMERO})
    validacion = clasificar(contrato, con_dos, reglas)
    assert validacion.clasificacion == "rechazado"
    assert "(CT-2026-011, CT-2026-099)" in validacion.motivo
    assert "pida el número al comercial" in validacion.motivo


# --- RN3 · Nuevo ---------------------------------------------------------------------
def test_cliente_conocido_con_otro_contrato_es_nuevo_con_aviso(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    validacion = clasificar(_extraccion("msg-001", reglas), maestro, reglas)
    assert validacion.clasificacion == "nuevo"
    assert validacion.avisos == [
        "el cliente ya tiene en el maestro: CT-2025-018. Revise que no sea el mismo contrato"
    ]


def test_cliente_desconocido_es_nuevo_sin_aviso(reglas: Reglas, maestro: list[FilaMaestro]) -> None:
    contrato = _clinica(
        reglas,
        id_contrato=campo("CT-2026-777", "encabezado"),
        nit_cliente=campo("811000111", "clausula_partes"),
    )
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "nuevo"
    assert validacion.avisos == []


# --- RN5 · Revisión ------------------------------------------------------------------
def test_mismo_numero_con_otro_nit_es_un_conflicto(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    contrato = _clinica(reglas, nit_cliente=campo("811000111", "clausula_partes"))
    validacion = clasificar(contrato, maestro, reglas)
    revision = {r.campo: r.motivo for r in validacion.requiere_revision}
    assert revision["nit_cliente"] == (
        "el documento dice 811000111, pero en el maestro el CT-2026-012 es del NIT 890903456"
    )


def test_los_campos_dudosos_van_a_revision_con_su_motivo(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    validacion = clasificar(_extraccion("msg-006", reglas), maestro, reglas)
    assert validacion.clasificacion == "nuevo"
    assert [r.campo for r in validacion.requiere_revision] == [
        "valor",
        "fecha_inicio",
        "fecha_fin",
        "requiere_poliza",
    ]
    assert validacion.requiere_revision[0].motivo == (
        "el contrato dice que no tiene un valor determinado (confianza 0.6)"
    )


# --- RN9 · Póliza tras ampliar el plazo ----------------------------------------------
def test_ampliar_el_plazo_de_un_contrato_con_poliza_avisa(
    reglas: Reglas, maestro: list[FilaMaestro]
) -> None:
    validacion = clasificar(_extraccion("msg-003", reglas), maestro, reglas)
    assert any("(RN9)" in aviso for aviso in validacion.avisos)


def test_ampliar_el_plazo_sin_poliza_no_avisa(reglas: Reglas, maestro: list[FilaMaestro]) -> None:
    # CT-2026-012 no tiene póliza: ampliar su plazo no exige nada.
    contrato = _clinica(reglas, fecha_fin=campo(date(2027, 5, 14), "fecha_explicita"))
    validacion = clasificar(contrato, maestro, reglas)
    assert validacion.clasificacion == "actualizacion"
    assert not any("(RN9)" in aviso for aviso in validacion.avisos)


# --- Similitud -----------------------------------------------------------------------
def test_similitud() -> None:
    assert similitud("Mesa de servicio TI", "MESA DE SERVICIO TI nivel 1") == 1.0
    assert similitud("Célula ágil", "celula agil") == 1.0  # sin tildes ni mayúsculas
    assert similitud("Soporte SAP", "Portal de pedidos B2B") < 0.5
