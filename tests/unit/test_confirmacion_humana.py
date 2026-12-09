"""Pruebas de la confirmación humana controlada por el servidor (Paso 14, CA3), con el
modelo FALSO y las herramientas reales sobre un out/ temporal.

Lo que se comprueba:
- pedir contratos_confirmar_campo crea una TARJETA y no escribe nada (D76);
- solo resolver(..., aprobar=True) la ejecuta (D77); un "sí" escrito no aprueba;
- rechazar no escribe; una tarjeta no se resuelve dos veces;
- el modelo se llama UNA vez, cuando ya no quedan tarjetas (D79), y recibe las decisiones
  en un aviso del sistema (D78);
- un mensaje nuevo cancela las tarjetas abiertas (D80);
- quién confirmó es el usuario de la sesión (D81).
"""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.ciclo import Agente
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.falso import ModeloFalso, pide, pide_varias, responde
from registro_contratos.agente.llm.tipos import (
    LlamadaHerramienta,
    Mensaje,
    ResultadoHerramienta,
    Texto,
)
from registro_contratos.agente.sesion import Sesion
from registro_contratos.dominio.extraccion.almacen import leer_extraccion

HOY = date(2026, 9, 3)
EXTRAER_006 = pide("contratos_extraer", {"mensaje_id": "msg-006"})
CORREGIR_FIN: dict[str, object] = {
    "mensaje_id": "msg-006",
    "campo": "fecha_fin",
    "decision": "corregir",
    "valor": "2027-08-31",
}
TARJETA_FIN = (
    "Se escribirá «2027-08-31» en fecha_fin de CM-2026-03 (msg-006); "
    "el documento decía «2027-07-31»."
)


@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


@pytest.fixture
def sesion(tmp_path: Path) -> Sesion:
    return Sesion.nueva(
        hoy=HOY,
        carpeta_out=tmp_path / "out",
        reloj=lambda: datetime(2026, 9, 3, 12, tzinfo=UTC),
        usuario="laura",
    )


def _agente(falso: ModeloFalso, instrucciones: Instrucciones) -> Agente:
    return Agente(adaptador=falso, instrucciones=instrucciones)


def _confirmaciones(sesion: Sesion) -> list[tuple[str, str, str]]:
    """Las confirmaciones guardadas en la extracción de msg-006: (campo, valor, quién)."""
    guardada = leer_extraccion(sesion.contexto.ruta_out("extracciones"), "msg-006")
    assert guardada is not None
    return [(c.campo, c.valor_confirmado, c.confirmado_por) for c in guardada.confirmaciones]


def _resultados(mensaje: Mensaje) -> list[ResultadoHerramienta]:
    return [b for b in mensaje.bloques if isinstance(b, ResultadoHerramienta)]


def _texto(mensaje: Mensaje) -> str:
    return "\n".join(b.texto for b in mensaje.bloques if isinstance(b, Texto))


def _verificar_historial_valido(mensajes: Sequence[Mensaje]) -> None:
    """Lo que exige la API (igual que en test_ciclo.py): cada pedido de herramienta con su
    resultado en el mensaje siguiente; un mensaje de sistema va DESPUÉS de uno del usuario
    y al final o antes del asistente (la prueba real con el modelo encontró esta regla)."""
    for i, mensaje in enumerate(mensajes):
        if mensaje.rol == "asistente":
            pedidos = {b.id for b in mensaje.bloques if isinstance(b, LlamadaHerramienta)}
            if pedidos:
                assert {r.llamada_id for r in _resultados(mensajes[i + 1])} == pedidos
        if mensaje.rol == "sistema":
            assert i > 0 and mensajes[i - 1].rol == "usuario"
            assert i == len(mensajes) - 1 or mensajes[i + 1].rol == "asistente"


def _log_de_herramientas(sesion: Sesion) -> list[dict[str, object]]:
    lineas = sesion.contexto.ruta_log.read_text(encoding="utf-8").splitlines()
    return [json.loads(linea) for linea in lineas if "llamada_herramienta" in linea]


# --- La tarjeta (D76) ------------------------------------------------------------------
def test_pedir_la_confirmacion_crea_una_tarjeta_y_no_escribe(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [EXTRAER_006, pide("contratos_confirmar_campo", CORREGIR_FIN), responde("Espero.")]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "el fin es 2027-08-31")

    assert [ll.estado for ll in turno.llamadas] == ["ok", "pendiente"]
    [tarjeta] = turno.pendientes
    assert (tarjeta.id, tarjeta.herramienta, tarjeta.tarjeta) == (
        "conf-1", "contratos_confirmar_campo", TARJETA_FIN,
    )
    assert _confirmaciones(sesion) == []  # nada se escribió
    # El modelo sabe que espera la decisión de la analista, y qué dice la tarjeta.
    [resultado] = _resultados(falso.envios[2].mensajes[-1])
    error = json.loads(resultado.contenido)["error"]
    assert error.startswith("Pendiente de aprobación (conf-1): " + TARJETA_FIN)
    # El log lo registra (CA4) sin el valor: la tarjeta no va al log.
    assert _log_de_herramientas(sesion)[-1]["resumen"] == "pendiente de aprobación (conf-1)"
    assert "2027-08-31" not in sesion.contexto.ruta_log.read_text(encoding="utf-8")


def test_sin_extraccion_o_con_un_valor_malo_no_hay_tarjeta(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    malo = {**CORREGIR_FIN, "valor": "31/08/2027"}
    falso = ModeloFalso(
        [
            pide("contratos_confirmar_campo", CORREGIR_FIN),  # todavía no se extrajo
            EXTRAER_006,
            pide("contratos_confirmar_campo", malo),  # formato de fecha equivocado
            responde("Revisemos el formato."),
        ]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "confirma el fin")
    assert [ll.estado for ll in turno.llamadas] == ["error", "ok", "error"]
    assert turno.pendientes == ()
    [resultado] = _resultados(falso.envios[3].mensajes[-1])
    assert resultado.es_error  # el modelo recibe el error y puede corregir el pedido
    assert "AAAA-MM-DD" in json.loads(resultado.contenido)["error"]


# --- Aprobar (D77, D79, D81) -----------------------------------------------------------
def test_msg_006_de_punta_a_punta_con_cuatro_aprobaciones(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    decisiones: list[dict[str, object]] = [
        {"mensaje_id": "msg-006", "campo": "valor", "decision": "aceptar"},
        {"mensaje_id": "msg-006", "campo": "fecha_inicio", "decision": "aceptar"},
        CORREGIR_FIN,
        {"mensaje_id": "msg-006", "campo": "requiere_poliza", "decision": "aceptar"},
    ]
    falso = ModeloFalso(
        [
            EXTRAER_006,
            pide_varias([("contratos_confirmar_campo", d) for d in decisiones]),
            responde("Hay 4 tarjetas esperando su decisión."),
            # Lo que hará el modelo cuando reciba las 4 aprobaciones juntas:
            pide("contratos_registrar", {"mensaje_id": "msg-006"}),
            responde("Registré CM-2026-03."),
        ]
    )
    agente = _agente(falso, instrucciones)
    primero = agente.responder(sesion, "acepto todo menos el fin, que es 2027-08-31")
    assert [t.id for t in primero.pendientes] == ["conf-1", "conf-2", "conf-3", "conf-4"]
    assert len(falso.envios) == 3

    # Las tres primeras: se ejecutan, pero el modelo NO se llama (D79).
    esperados = ["Quedan 3 confirmaciones", "Quedan 2 confirmaciones", "Queda 1 confirmación"]
    for confirmacion_id, esperado in zip(["conf-1", "conf-2", "conf-3"], esperados, strict=True):
        turno = agente.resolver(sesion, confirmacion_id, aprobar=True)
        assert turno.motivo == "esperando_aprobacion"
        assert turno.texto.startswith(f"Listo. {esperado}")
        assert [ll.estado for ll in turno.llamadas] == ["ok"]
        assert len(falso.envios) == 3
    # La última: se ejecuta y el modelo sigue, con las 4 decisiones en UN aviso (D78).
    ultimo = agente.resolver(sesion, "conf-4", aprobar=True)
    assert ultimo.motivo == "respondio"
    assert ultimo.texto == "Registré CM-2026-03."
    assert [ll.herramienta for ll in ultimo.llamadas] == [
        "contratos_confirmar_campo",
        "contratos_registrar",
    ]
    *_, accion, aviso = falso.envios[3].mensajes
    assert _texto(accion).startswith("[Acción en pantalla")  # la API lo exige antes del aviso
    assert aviso.rol == "sistema"
    assert [f"aprobó conf-{n}" in _texto(aviso) for n in range(1, 5)] == [True] * 4

    # Lo confirmó la usuaria de la sesión, no el modelo (D81), y el maestro quedó escrito.
    assert _confirmaciones(sesion) == [
        ("valor", "0", "laura"),
        ("fecha_inicio", "2026-08-01", "laura"),
        ("fecha_fin", "2027-08-31", "laura"),
        ("requiere_poliza", "true", "laura"),
    ]
    maestro = sesion.contexto.ruta_out("sharepoint", "maestro-contratos.csv")
    assert "CM-2026-03" in maestro.read_text(encoding="utf-8")
    for envio in falso.envios:
        _verificar_historial_valido(envio.mensajes)


def test_una_tarjeta_no_se_resuelve_dos_veces(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            EXTRAER_006,
            pide("contratos_confirmar_campo", CORREGIR_FIN),
            responde("Espero."),
            responde("Quedó confirmado."),
        ]
    )
    agente = _agente(falso, instrucciones)
    agente.responder(sesion, "el fin es 2027-08-31")
    assert agente.resolver(sesion, "conf-1", aprobar=True).motivo == "respondio"

    otra_vez = agente.resolver(sesion, "conf-1", aprobar=True)
    assert otra_vez.motivo == "confirmacion_no_encontrada"
    assert "ya no está pendiente" in otra_vez.texto
    assert len(_confirmaciones(sesion)) == 1  # se escribió una sola vez
    assert len(falso.envios) == 4  # y el modelo no se volvió a llamar


# --- Rechazar y cancelar (D80) ----------------------------------------------------------
def test_rechazar_no_escribe_y_el_modelo_se_entera(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            EXTRAER_006,
            pide("contratos_confirmar_campo", CORREGIR_FIN),
            responde("Espero."),
            responde("¿Qué fecha de fin corresponde?"),
        ]
    )
    agente = _agente(falso, instrucciones)
    agente.responder(sesion, "el fin es 2027-08-31")
    turno = agente.resolver(sesion, "conf-1", aprobar=False)

    assert turno.motivo == "respondio"
    assert [ll.estado for ll in turno.llamadas] == ["rechazada"]
    assert _confirmaciones(sesion) == []
    aviso = falso.envios[3].mensajes[-1]
    assert aviso.rol == "sistema" and "rechazó conf-1" in _texto(aviso)
    assert _log_de_herramientas(sesion)[-1]["resumen"] == "rechazada por la analista (conf-1)"
    for envio in falso.envios:
        _verificar_historial_valido(envio.mensajes)


def test_un_si_escrito_no_aprueba_y_cancela_las_tarjetas(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            EXTRAER_006,
            pide("contratos_confirmar_campo", CORREGIR_FIN),
            responde("La tarjeta espera su decisión."),
            responde("Entendido."),
        ]
    )
    agente = _agente(falso, instrucciones)
    agente.responder(sesion, "el fin es 2027-08-31")
    turno = agente.responder(sesion, "sí, apruebo")

    assert [ll.estado for ll in turno.llamadas] == ["cancelada"]
    assert turno.pendientes == ()
    assert _confirmaciones(sesion) == []  # el "sí" no escribió nada
    # El modelo recibe el mensaje de la analista y, detrás, el aviso de la cancelación.
    *_, escrito, aviso = falso.envios[3].mensajes
    assert _texto(escrito) == "sí, apruebo"
    assert aviso.rol == "sistema" and "se cancelaron" in _texto(aviso)
    assert agente.resolver(sesion, "conf-1", aprobar=True).motivo == "confirmacion_no_encontrada"
    _verificar_historial_valido(sesion.historial)


def test_la_sesion_guarda_el_usuario(tmp_path: Path) -> None:
    assert Sesion.nueva(hoy=HOY, carpeta_out=tmp_path).usuario == "analista"
    assert Sesion.nueva(hoy=HOY, carpeta_out=tmp_path, usuario="laura").usuario == "laura"
