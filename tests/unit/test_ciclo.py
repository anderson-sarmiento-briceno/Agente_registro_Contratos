"""Pruebas del ciclo del agente y de la sesión (Paso 13), con el modelo FALSO: gratis, sin
red y siempre igual. Las herramientas son las reales: leen datos/ (solo lectura) y
escriben en un out/ temporal."""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.ciclo import (
    MENSAJE_CONTEXTO_LLENO,
    MENSAJE_CORTADA,
    MENSAJE_RECHAZO,
    Agente,
    Topes,
    nombres_de,
)
from registro_contratos.agente.instrucciones import Instrucciones, cargar_instrucciones
from registro_contratos.agente.llm.falso import ModeloFalso, pide, pide_varias, responde
from registro_contratos.agente.llm.tipos import (
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    MotivoFin,
    Respuesta,
    ResultadoHerramienta,
    Texto,
    Uso,
)
from registro_contratos.agente.sesion import Sesion, aviso_de_fecha

HOY = date(2026, 9, 3)


@pytest.fixture(scope="module")
def instrucciones() -> Instrucciones:
    return cargar_instrucciones()


@pytest.fixture
def sesion(tmp_path: Path) -> Sesion:
    return Sesion.nueva(
        hoy=HOY,
        carpeta_out=tmp_path / "out",
        reloj=lambda: datetime(2026, 9, 3, 12, tzinfo=UTC),
    )


def _agente(
    falso: ModeloFalso, instrucciones: Instrucciones, topes: Topes | None = None
) -> Agente:
    return Agente(adaptador=falso, instrucciones=instrucciones, topes=topes)


def _respuesta(motivo: MotivoFin, *bloques: Texto | LlamadaHerramienta) -> Respuesta:
    return Respuesta(
        bloques=list(bloques), motivo_fin=motivo, uso=Uso(entrada=10), modelo="modelo-falso"
    )


def _resultados(mensaje: Mensaje) -> list[ResultadoHerramienta]:
    return [b for b in mensaje.bloques if isinstance(b, ResultadoHerramienta)]


def _verificar_historial_valido(mensajes: Sequence[Mensaje]) -> None:
    """Lo que exige la API de lo que se le envía:
    - cada pedido de herramienta tiene su resultado en el mensaje siguiente;
    - un mensaje de sistema nunca va de primero y va al final o antes del asistente."""
    for i, mensaje in enumerate(mensajes):
        if mensaje.rol == "asistente":
            pedidos = {b.id for b in mensaje.bloques if isinstance(b, LlamadaHerramienta)}
            if pedidos:
                assert i + 1 < len(mensajes), "un pedido de herramienta quedó sin resultado"
                assert {r.llamada_id for r in _resultados(mensajes[i + 1])} == pedidos
        if mensaje.rol == "sistema":
            assert i > 0
            assert i == len(mensajes) - 1 or mensajes[i + 1].rol == "asistente"


# --- De punta a punta ---------------------------------------------------------------
def test_procesa_un_mensaje_de_punta_a_punta(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            pide("contratos_leer_buzon"),
            pide("contratos_extraer", {"mensaje_id": "msg-001"}),
            pide("contratos_validar", {"mensaje_id": "msg-001"}),
            pide("contratos_registrar", {"mensaje_id": "msg-001"}),
            responde("Registré el contrato CT-2026-015."),
        ]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "Procesa el mensaje msg-001")

    assert turno.motivo == "respondio"
    assert turno.texto == "Registré el contrato CT-2026-015."
    assert nombres_de(turno.llamadas) == [
        "contratos_leer_buzon",
        "contratos_extraer",
        "contratos_validar",
        "contratos_registrar",
    ]
    assert all(llamada.estado == "ok" for llamada in turno.llamadas)
    # El resumen de la tabla es la frase del log de cada herramienta (D74).
    assert turno.llamadas[0].resumen.startswith("6 pendientes, 5 con contrato")
    # El maestro de la copia de trabajo quedó escrito por la herramienta real.
    maestro = sesion.contexto.ruta_out("sharepoint", "maestro-contratos.csv")
    assert "CT-2026-015" in maestro.read_text(encoding="utf-8")
    # El modelo recibió el prompt real y los resultados de las herramientas.
    assert falso.envios[0].sistema == instrucciones.texto
    [resultado] = _resultados(falso.envios[1].mensajes[-1])
    assert json.loads(resultado.contenido)["ok"] is True
    assert not resultado.es_error
    for envio in falso.envios:
        _verificar_historial_valido(envio.mensajes)
    assert turno.uso == Uso(entrada=500, salida=100)  # 5 llamadas de 100 + 20
    assert sesion.uso == turno.uso


def test_las_herramientas_pedidas_juntas_se_devuelven_juntas_y_en_orden(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            pide_varias([("contratos_leer_buzon", {}), ("contratos_consultar_maestro", {})]),
            responde("Listo."),
        ]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "¿Qué hay?")
    assert nombres_de(turno.llamadas) == ["contratos_leer_buzon", "contratos_consultar_maestro"]
    resultados = _resultados(falso.envios[1].mensajes[-1])  # un solo mensaje con los dos
    assert [r.llamada_id for r in resultados] == ["llamada-1", "llamada-2"]


# --- La fecha de hoy (D70) -----------------------------------------------------------
def test_la_fecha_va_una_sola_vez_justo_despues_del_primer_mensaje(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso([responde("Hola."), responde("Sigo aquí.")])
    agente = _agente(falso, instrucciones)
    agente.responder(sesion, "Hola")
    agente.responder(sesion, "¿Sigue ahí?")

    primera, segunda = falso.envios
    assert [m.rol for m in primera.mensajes] == ["usuario", "sistema"]
    assert primera.mensajes[1] == Mensaje.del_sistema(aviso_de_fecha(HOY))
    assert [m.rol for m in segunda.mensajes] == ["usuario", "sistema", "asistente", "usuario"]
    assert "2026-09-03 (jueves)" in aviso_de_fecha(HOY)
    # Lo enviado la primera vez es el comienzo exacto de lo enviado después (caché, D57).
    assert segunda.mensajes[:2] == primera.mensajes


def test_si_la_primera_llamada_falla_la_fecha_no_queda_suelta(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    caida = ErrorLLM("El servicio está sobrecargado.", reintentable=True, causa="sobrecarga")
    falso = ModeloFalso([caida, responde("Ahora sí.")])
    agente = _agente(falso, instrucciones)

    primero = agente.responder(sesion, "Hola")
    assert primero.motivo == "error_modelo"
    assert primero.texto == "El servicio está sobrecargado."

    segundo = agente.responder(sesion, "¿Ya?")  # la sesión sigue viva
    assert segundo.texto == "Ahora sí."
    assert [m.rol for m in falso.envios[1].mensajes] == ["usuario", "usuario", "sistema"]
    _verificar_historial_valido(sesion.historial)


# --- Topes (D69) ---------------------------------------------------------------------
def test_tope_de_iteraciones_por_turno(sesion: Sesion, instrucciones: Instrucciones) -> None:
    falso = ModeloFalso([pide("contratos_leer_buzon")] * 3 + [responde("Sigo.")])
    agente = _agente(falso, instrucciones, Topes(iteraciones=3))

    turno = agente.responder(sesion, "Procesa todo")
    assert turno.motivo == "tope_iteraciones"
    assert "límite de 3 pasos" in turno.texto
    assert "3 llamadas a herramientas" in turno.texto
    _verificar_historial_valido(sesion.historial)

    siguiente = agente.responder(sesion, "continúa")  # se puede seguir en el turno siguiente
    assert siguiente.motivo == "respondio"


def test_tope_de_tokens_por_sesion(sesion: Sesion, instrucciones: Instrucciones) -> None:
    falso = ModeloFalso([pide("contratos_leer_buzon")] * 5)
    # Cada respuesta falsa gasta 120 tokens: después de 2 llamadas (240) ya no hay otra.
    turno = _agente(falso, instrucciones, Topes(tokens_sesion=200)).responder(sesion, "Hola")
    assert turno.motivo == "tope_tokens_sesion"
    assert "límite de uso (200 tokens)" in turno.texto
    assert len(falso.envios) == 2


# --- Errores y casos especiales (D71, D72) -------------------------------------------
def test_una_herramienta_que_falla_vuelve_al_modelo_y_el_lote_sigue(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso(
        [
            pide("contratos_extraer", {"mensaje_id": "msg-005"}),  # una cotización: falla
            pide("contratos_leer_buzon"),
            responde("La cotización no se registra."),
        ]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "Procesa msg-005")
    assert [llamada.estado for llamada in turno.llamadas] == ["error", "ok"]
    [resultado] = _resultados(falso.envios[1].mensajes[-1])
    assert resultado.es_error
    assert json.loads(resultado.contenido)["ok"] is False
    assert turno.motivo == "respondio"


def test_una_herramienta_que_no_existe_es_un_error_mas(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso([pide("contratos_borrar_todo"), responde("No puedo.")])
    turno = _agente(falso, instrucciones).responder(sesion, "Borra todo")
    [llamada] = turno.llamadas
    assert llamada.estado == "error"
    assert "no existe" in llamada.resumen


def test_confirmar_un_campo_queda_pendiente_y_no_se_ejecuta(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    argumentos: dict[str, object] = {
        "mensaje_id": "msg-006",
        "campo": "valor",
        "decision": "aceptar",
    }
    falso = ModeloFalso(
        [pide("contratos_confirmar_campo", argumentos), responde("Espero su aprobación.")]
    )
    turno = _agente(falso, instrucciones).responder(sesion, "sí, acepto el valor")

    [llamada] = turno.pendientes
    assert llamada.herramienta == "contratos_confirmar_campo"
    assert llamada.estado == "pendiente"
    # No se ejecutó: no hay ninguna extracción (ni confirmación) guardada.
    assert not sesion.contexto.ruta_out("extracciones").exists()
    # El modelo recibió que la acción espera el botón Aprobar.
    [resultado] = _resultados(falso.envios[1].mensajes[-1])
    assert "Aprobar" in json.loads(resultado.contenido)["error"]
    # Y quedó en el log, como toda llamada (CA4).
    lineas = sesion.contexto.ruta_log.read_text(encoding="utf-8").splitlines()
    herramientas = [json.loads(linea) for linea in lineas if "llamada_herramienta" in linea]
    assert herramientas[-1]["resumen"] == "pendiente de aprobación"
    assert herramientas[-1]["mensaje_id"] == "msg-006"


def test_una_respuesta_cortada_no_ejecuta_lo_que_pidio(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    cortada = _respuesta(
        "tope_tokens",
        Texto(texto="Voy a registrar"),
        LlamadaHerramienta(id="t1", nombre="contratos_registrar", argumentos={"mensaje_id": "x"}),
    )
    turno = _agente(ModeloFalso([cortada]), instrucciones).responder(sesion, "Registra")
    assert turno.motivo == "respuesta_cortada"
    assert turno.texto == f"Voy a registrar\n\n{MENSAJE_CORTADA}"
    assert [llamada.estado for llamada in turno.llamadas] == ["no_ejecutada"]
    _verificar_historial_valido(sesion.historial)  # el pedido tiene su resultado "no ejecutado"
    assert not sesion.contexto.ruta_out("procesados.json").exists()


@pytest.mark.parametrize(
    ("motivo", "mensaje", "motivo_turno"),
    [
        ("rechazo", MENSAJE_RECHAZO, "rechazo"),
        ("contexto_lleno", MENSAJE_CONTEXTO_LLENO, "contexto_lleno"),
    ],
)
def test_el_codigo_explica_cuando_el_modelo_no_puede_responder(
    sesion: Sesion,
    instrucciones: Instrucciones,
    motivo: MotivoFin,
    mensaje: str,
    motivo_turno: str,
) -> None:
    falso = ModeloFalso([_respuesta(motivo)])
    turno = _agente(falso, instrucciones).responder(sesion, "Hola")
    assert (turno.motivo, turno.texto) == (motivo_turno, mensaje)


def test_una_pausa_del_proveedor_se_continua(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso([_respuesta("pausa", Texto(texto="Un momento…")), responde("Listo.")])
    turno = _agente(falso, instrucciones).responder(sesion, "Hola")
    assert turno.motivo == "respondio"
    assert len(falso.envios) == 2


# --- Log de las llamadas al modelo (D73) ---------------------------------------------
def test_cada_llamada_al_modelo_queda_en_el_log_sin_la_conversacion(
    sesion: Sesion, instrucciones: Instrucciones
) -> None:
    falso = ModeloFalso([pide("contratos_leer_buzon"), responde("Hay 6 mensajes.")])
    _agente(falso, instrucciones).responder(sesion, "texto privado de la analista")
    texto_log = sesion.contexto.ruta_log.read_text(encoding="utf-8")
    del_modelo = [
        json.loads(linea) for linea in texto_log.splitlines() if "llamada_modelo" in linea
    ]
    assert [linea["motivo_fin"] for linea in del_modelo] == ["herramientas", "fin"]
    assert del_modelo[0]["instrucciones"] == instrucciones.version
    assert del_modelo[0]["tokens_entrada"] == 100
    assert del_modelo[0]["sesion_id"] == sesion.id
    assert "texto privado" not in texto_log
    assert "Hay 6 mensajes" not in texto_log


# --- Sesión --------------------------------------------------------------------------
def test_una_sesion_nueva_tiene_su_propio_id_y_contexto(tmp_path: Path) -> None:
    una = Sesion.nueva(hoy=HOY, carpeta_out=tmp_path)
    otra = Sesion.nueva(hoy=HOY, carpeta_out=tmp_path)
    assert una.id != otra.id
    assert una.contexto.sesion_id == una.id
    assert una.hoy == HOY
    assert una.historial == ()
    assert isinstance(una.historial, tuple)  # el historial no se puede cambiar desde afuera
