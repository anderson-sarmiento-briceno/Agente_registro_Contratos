"""Pruebas de la confirmación de campos (HU-4, Paso 8): el dominio, sin herramientas."""

from datetime import date
from decimal import Decimal

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.buzon import documentos_del_mensaje
from registro_contratos.dominio.clasificacion import clasificar
from registro_contratos.dominio.confirmacion import (
    ConfirmacionInvalida,
    confirmar,
    conservar_confirmados,
    interpretar_valor,
)
from registro_contratos.dominio.extraccion.confianza import (
    ContratoExtraido,
    DecisionConfirmacion,
    campo,
)
from registro_contratos.dominio.extraccion.extractor import extraer_contrato
from registro_contratos.dominio.lectura import leer_correo, leer_maestro
from registro_contratos.dominio.reglas import Reglas

HOY = date(2026, 9, 3)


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


def _confirmar(
    contrato: ContratoExtraido, reglas: Reglas, nombre: str, valor: str | None = None
) -> ContratoExtraido:
    decision: DecisionConfirmacion = "corregir" if valor is not None else "aceptar"
    return confirmar(
        contrato,
        nombre=nombre,
        decision=decision,
        valor=valor,
        confirmado_por="analista",
        hoy=HOY,
        reglas=reglas,
    )


# --- Aceptar y corregir --------------------------------------------------------------
def test_aceptar_deja_el_valor_con_confianza_1_y_anota_la_decision(reglas: Reglas) -> None:
    contrato = _confirmar(_extraccion("msg-006", reglas), reglas, "valor")
    assert contrato.valor is not None
    assert (contrato.valor.valor, contrato.valor.confianza) == (Decimal("0"), 1.0)
    assert contrato.valor.metodo == "confirmado_por_persona"
    assert contrato.valor.nota == "confirmado por analista el 2026-09-03"
    assert contrato.valor_indeterminado  # confirmó el 0: sigue siendo por demanda
    [decision] = contrato.confirmaciones
    assert decision.model_dump() == {
        "campo": "valor",
        "decision": "aceptar",
        "valor_anterior": "0",
        "valor_confirmado": "0",
        "confirmado_por": "analista",
        "fecha": HOY,
    }


def test_corregir_guarda_el_valor_nuevo_y_el_anterior(reglas: Reglas) -> None:
    contrato = _confirmar(_extraccion("msg-006", reglas), reglas, "fecha_fin", "2027-08-31")
    assert contrato.fecha_fin is not None and contrato.fecha_fin.valor == date(2027, 8, 31)
    assert contrato.confirmaciones[0].valor_anterior == "2027-07-31"
    assert "fecha_fin" not in contrato.campos_baja_confianza(reglas.umbral_revision)
    assert contrato.campos_confirmados() == ["fecha_fin"]


def test_corregir_el_valor_deja_de_ser_por_demanda(reglas: Reglas) -> None:
    contrato = _confirmar(_extraccion("msg-006", reglas), reglas, "valor", "50000000")
    assert not contrato.valor_indeterminado


def test_las_confirmaciones_se_acumulan_en_orden(reglas: Reglas) -> None:
    contrato = _extraccion("msg-006", reglas)
    for nombre in ("valor", "fecha_inicio", "fecha_fin", "requiere_poliza"):
        contrato = _confirmar(contrato, reglas, nombre)
    assert [c.campo for c in contrato.confirmaciones] == [
        "valor",
        "fecha_inicio",
        "fecha_fin",
        "requiere_poliza",
    ]
    assert contrato.campos_baja_confianza(reglas.umbral_revision) == []


# --- El valor corregido se valida como uno extraído ---------------------------------
@pytest.mark.parametrize(
    ("nombre", "texto", "esperado"),
    [
        ("valor", "265000000", Decimal("265000000")),
        ("valor", "120000.00", Decimal("120000.00")),
        ("fecha_fin", " 2027-08-31 ", date(2027, 8, 31)),
        ("requiere_poliza", "false", False),
        ("tipo_poliza", "cumplimiento;calidad", ["cumplimiento", "calidad"]),
        ("tipo_poliza", "", []),
        ("moneda", "usd", "USD"),
        ("pais", "co", "CO"),
        ("id_contrato", "CT-2026-020", "CT-2026-020"),
    ],
)
def test_interpretar_valores_validos(
    reglas: Reglas, nombre: str, texto: str, esperado: object
) -> None:
    assert interpretar_valor(nombre, texto, reglas) == esperado


@pytest.mark.parametrize(
    ("nombre", "texto", "pista"),
    [
        ("valor", "265.000.000", "sin separadores"),
        ("valor", "-5", "debe ser un número"),  # sin signo: un valor nunca es negativo
        ("fecha_fin", "31/08/2027", "AAAA-MM-DD"),
        ("fecha_fin", "2027-02-30", "no es una fecha válida"),
        ("requiere_poliza", "si", "true o false"),
        ("tipo_poliza", "seriedad", "no es un valor permitido"),
        ("moneda", "EUR", "no es un valor permitido"),
        ("pais", "MX", "no es un valor permitido"),
        ("nit_cliente", "890.900.111", "formato esperado"),
        ("id_contrato", "ct 2026", "formato esperado"),
    ],
)
def test_interpretar_valores_invalidos(reglas: Reglas, nombre: str, texto: str, pista: str) -> None:
    with pytest.raises(ConfirmacionInvalida, match=pista):
        interpretar_valor(nombre, texto, reglas)


# --- Lo que no se puede confirmar ----------------------------------------------------
def test_aceptar_con_un_valor_no_se_permite(reglas: Reglas) -> None:
    with pytest.raises(ConfirmacionInvalida, match="para aceptar no se envía un valor"):
        confirmar(
            _extraccion("msg-006", reglas),
            nombre="valor",
            decision="aceptar",
            valor="0",
            confirmado_por="analista",
            hoy=HOY,
            reglas=reglas,
        )


def test_corregir_sin_valor_no_se_permite(reglas: Reglas) -> None:
    with pytest.raises(ConfirmacionInvalida, match="hay que dar el valor correcto"):
        confirmar(
            _extraccion("msg-006", reglas),
            nombre="valor",
            decision="corregir",
            valor="  ",
            confirmado_por="analista",
            hoy=HOY,
            reglas=reglas,
        )


def test_no_se_acepta_un_campo_que_no_se_encontro(reglas: Reglas) -> None:
    contrato = _extraccion("msg-006", reglas).model_copy(
        update={"fecha_fin": campo(None, "no_encontrado")}
    )
    with pytest.raises(ConfirmacionInvalida, match="no tiene un valor propuesto"):
        _confirmar(contrato, reglas, "fecha_fin")


def test_un_otrosi_no_trata_el_objeto(reglas: Reglas) -> None:
    with pytest.raises(ConfirmacionInvalida, match="no trata el campo objeto"):
        _confirmar(_extraccion("msg-003", reglas), reglas, "objeto", "Otro objeto")


def test_un_campo_que_no_va_al_maestro_no_se_confirma(reglas: Reglas) -> None:
    with pytest.raises(ConfirmacionInvalida, match="fecha_firma no se puede confirmar"):
        _confirmar(_extraccion("msg-006", reglas), reglas, "fecha_firma", "2026-08-01")


def test_la_fecha_de_fin_no_puede_quedar_antes_del_inicio(reglas: Reglas) -> None:
    with pytest.raises(ConfirmacionInvalida, match="quedaría antes del inicio"):
        _confirmar(_extraccion("msg-006", reglas), reglas, "fecha_fin", "2026-07-01")


# --- Volver a extraer (decisión 1 del Paso 8) ----------------------------------------
def test_volver_a_extraer_conserva_lo_confirmado(reglas: Reglas) -> None:
    confirmado = _confirmar(_extraccion("msg-006", reglas), reglas, "fecha_fin", "2027-08-31")
    nuevo = conservar_confirmados(_extraccion("msg-006", reglas), confirmado)
    assert nuevo.fecha_fin is not None and nuevo.fecha_fin.valor == date(2027, 8, 31)
    assert nuevo.confirmaciones == confirmado.confirmaciones
    assert nuevo.avisos[-1] == (
        "se conservaron los campos que ya había confirmado la analista: fecha_fin"
    )
    # Lo que no se confirmó sale de la extracción nueva: sigue en revisión.
    assert "valor" in nuevo.campos_baja_confianza(reglas.umbral_revision)


def test_sin_extraccion_anterior_no_cambia_nada(reglas: Reglas) -> None:
    nuevo = _extraccion("msg-006", reglas)
    assert conservar_confirmados(nuevo, None) == nuevo


# --- Un conflicto confirmado deja de bloquear (decisión 2 del Paso 8) ----------------
def test_un_conflicto_confirmado_ya_no_va_a_revision(reglas: Reglas) -> None:
    maestro = leer_maestro(RAIZ_PROYECTO).datos
    # msg-004 es el CT-2026-012; con otro NIT es un conflicto con el maestro (RN5).
    contrato = _extraccion("msg-004", reglas).model_copy(
        update={
            "nit_cliente": campo("811000111", "clausula_partes"),
            "valor": campo(Decimal("250000000"), "clausula_valor"),
        }
    )
    # D141: además, un contrato (no otrosí) que cambia el valor deja el valor en revisión.
    assert [r.campo for r in clasificar(contrato, maestro, reglas).requiere_revision] == [
        "nit_cliente",
        "valor",
    ]
    confirmado = _confirmar(contrato, reglas, "nit_cliente")
    assert [r.campo for r in clasificar(confirmado, maestro, reglas).requiere_revision] == [
        "valor"
    ]
    confirmado = _confirmar(confirmado, reglas, "valor")
    assert clasificar(confirmado, maestro, reglas).requiere_revision == []
