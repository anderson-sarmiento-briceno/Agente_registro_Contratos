"""Pruebas de los tipos propios del adaptador, del modelo falso y de las definiciones de
herramientas (Paso 11). Ninguna usa la red ni gasta dinero."""

import pytest
from pydantic import BaseModel, ValidationError

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.llm.adaptador import AdaptadorLLM, definiciones_de
from registro_contratos.agente.llm.falso import ModeloFalso, pide, pide_varias, responde
from registro_contratos.agente.llm.tipos import (
    BloqueOpaco,
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    Respuesta,
    ResultadoHerramienta,
    Texto,
    Uso,
)
from registro_contratos.config import Configuracion
from registro_contratos.herramientas.base import (
    REGISTRO,
    Argumentos,
    Registro,
    Resultado,
    exito,
)
from registro_contratos.herramientas.contexto import Contexto

LAS_HERRAMIENTAS = [
    "contratos_leer_buzon",
    "contratos_extraer",
    "contratos_validar",
    "contratos_confirmar_campo",
    "contratos_registrar",
    "contratos_descartar",  # la 8.ª (D143, Paso 22)
    "contratos_alertas",
    "contratos_consultar_maestro",
]


# --- Tipos ---------------------------------------------------------------------------
def test_respuesta_separa_texto_y_llamadas_y_conserva_los_opacos() -> None:
    opaco = BloqueOpaco(proveedor="anthropic", datos={"type": "thinking", "signature": "s"})
    llamada = LlamadaHerramienta(id="t1", nombre="contratos_leer_buzon", argumentos={})
    respuesta = Respuesta(
        bloques=[opaco, Texto(texto="Reviso"), llamada, Texto(texto="el buzón.")],
        motivo_fin="herramientas",
        uso=Uso(entrada=10, salida=2),
        modelo="m",
    )
    assert respuesta.texto == "Reviso\nel buzón."
    assert respuesta.llamadas == [llamada]
    mensaje = respuesta.como_mensaje()
    assert mensaje.rol == "asistente"
    assert mensaje.bloques == respuesta.bloques  # nada se pierde, ni el bloque opaco


def test_los_mensajes_son_inmutables() -> None:
    mensaje = Mensaje.del_usuario("hola")
    with pytest.raises(ValidationError):
        mensaje.rol = "asistente"  # type: ignore[misc]


def test_un_mensaje_va_y_vuelve_por_json_sin_cambios() -> None:
    """Sirve para guardar la sesión (Paso 16): el campo `tipo` dice qué bloque es."""
    mensaje = Mensaje(
        rol="asistente",
        bloques=[
            Texto(texto="Voy"),
            LlamadaHerramienta(id="t1", nombre="contratos_extraer", argumentos={"mensaje_id": "a"}),
            BloqueOpaco(proveedor="anthropic", datos={"type": "thinking", "thinking": ""}),
        ],
    )
    assert Mensaje.model_validate_json(mensaje.model_dump_json()) == mensaje


def test_con_resultados_junta_todos_en_un_mensaje_del_usuario() -> None:
    resultados = [
        ResultadoHerramienta(llamada_id="t1", contenido="{}"),
        ResultadoHerramienta(llamada_id="t2", contenido="falló", es_error=True),
    ]
    mensaje = Mensaje.con_resultados(resultados)
    assert mensaje.rol == "usuario"
    assert mensaje.bloques == resultados


def test_uso_se_suma_y_tiene_total() -> None:
    uso = Uso(entrada=10, salida=5, cache_leida=100).mas(Uso(entrada=1, cache_escrita=50))
    assert uso == Uso(entrada=11, salida=5, cache_leida=100, cache_escrita=50)
    assert uso.total == 166


def test_error_llm_lleva_mensaje_causa_y_si_es_reintentable() -> None:
    error = ErrorLLM("No hay conexión.", reintentable=True, causa="red")
    assert str(error) == error.mensaje == "No hay conexión."
    assert error.reintentable
    assert error.causa == "red"


# --- Configuración: esfuerzo (D58) ---------------------------------------------------
@pytest.mark.parametrize(
    ("valor", "esperado"), [("high", "high"), ("low", "low"), ("", None), ("  ", None)]
)
def test_esfuerzo_valido_o_vacio(valor: str, esperado: str | None) -> None:
    config = Configuracion(_env_file=None, llm_esfuerzo=valor)
    assert config.llm_esfuerzo == esperado


def test_esfuerzo_mal_escrito_se_rechaza_al_arrancar() -> None:
    with pytest.raises(ValidationError):
        Configuracion(_env_file=None, llm_esfuerzo="alto")


# --- Configuración: topes del ciclo (D69) --------------------------------------------
def test_topes_por_defecto_y_vacios() -> None:
    config = Configuracion(_env_file=None, llm_tope_iteraciones="", llm_tope_tokens_sesion="")
    # El de tokens subió de 400.000 a 1.000.000 en el Paso 19 (D122).
    assert (config.llm_tope_iteraciones, config.llm_tope_tokens_sesion) == (25, 1_000_000)


def test_topes_configurados() -> None:
    config = Configuracion(_env_file=None, llm_tope_iteraciones="10", llm_tope_tokens_sesion=5000)
    assert (config.llm_tope_iteraciones, config.llm_tope_tokens_sesion) == (10, 5000)


@pytest.mark.parametrize(("iteraciones", "tokens"), [("0", 5000), ("mucho", 5000), ("10", 10)])
def test_un_tope_no_valido_se_rechaza_al_arrancar(iteraciones: str, tokens: int) -> None:
    with pytest.raises(ValidationError):
        Configuracion(
            _env_file=None, llm_tope_iteraciones=iteraciones, llm_tope_tokens_sesion=tokens
        )


# --- Definiciones de herramientas ----------------------------------------------------
def test_definiciones_de_las_herramientas_en_orden_fijo() -> None:
    definiciones = definiciones_de(REGISTRO)
    assert [d.nombre for d in definiciones] == LAS_HERRAMIENTAS
    for definicion in definiciones:
        assert definicion.descripcion
        assert definicion.esquema["type"] == "object"
        # Un argumento inventado por el modelo se rechaza (extra="forbid").
        assert definicion.esquema["additionalProperties"] is False
    # Siempre iguales entre llamadas: si cambiaran, la caché no se reutilizaría (D59).
    assert definiciones_de(REGISTRO) == definiciones


def test_el_esquema_sale_de_los_argumentos_de_la_herramienta() -> None:
    class Datos(BaseModel):
        ok: bool

    class EcoArgs(Argumentos):
        texto: str

    registro = Registro()

    @registro.herramienta(nombre="eco", descripcion="Repite el texto.", argumentos=EcoArgs)
    def eco(args: EcoArgs, ctx: Contexto) -> Resultado[Datos]:
        return exito(Datos(ok=True))

    [definicion] = definiciones_de(registro)
    assert definicion.nombre == "eco"
    assert definicion.descripcion == "Repite el texto."
    assert definicion.esquema == EcoArgs.model_json_schema()


# --- Modelo falso --------------------------------------------------------------------
def test_el_modelo_falso_cumple_el_protocolo() -> None:
    adaptador: AdaptadorLLM = ModeloFalso([])  # mypy verifica que cumple AdaptadorLLM
    assert adaptador.modelo == "modelo-falso"


def test_el_modelo_falso_sigue_el_guion_y_anota_lo_enviado() -> None:
    falso = ModeloFalso([pide("contratos_leer_buzon"), responde("Hay 6 mensajes.")])
    historial = [Mensaje.del_usuario("¿Qué hay en el buzón?")]
    herramientas = definiciones_de(REGISTRO)

    primera = falso.enviar(sistema="prompt", mensajes=historial, herramientas=herramientas)
    assert primera.motivo_fin == "herramientas"
    assert [(ll.nombre, ll.argumentos) for ll in primera.llamadas] == [
        ("contratos_leer_buzon", {})
    ]

    historial.append(primera.como_mensaje())  # la lista original crece…
    segunda = falso.enviar(sistema="prompt", mensajes=historial, herramientas=[])
    assert segunda.motivo_fin == "fin"
    assert segunda.texto == "Hay 6 mensajes."

    # …pero lo anotado en la primera llamada no cambia (se guardó una copia).
    assert len(falso.envios[0].mensajes) == 1
    assert len(falso.envios[1].mensajes) == 2
    assert falso.envios[0].sistema == "prompt"
    assert len(falso.envios[0].herramientas) == len(LAS_HERRAMIENTAS)
    assert falso.pendientes == 0


def test_el_modelo_falso_avisa_si_se_acaba_el_guion() -> None:
    falso = ModeloFalso([responde("listo")])
    falso.enviar(sistema="", mensajes=[], herramientas=[])
    with pytest.raises(ErrorLLM) as error:
        falso.enviar(sistema="", mensajes=[], herramientas=[])
    assert error.value.causa == "guion"
    assert "llamada 2" in error.value.mensaje


def test_el_modelo_falso_puede_fallar_como_el_real() -> None:
    caida = ErrorLLM("sobrecargado", reintentable=True, causa="sobrecarga")
    falso = ModeloFalso([caida, responde("ya volví")])
    with pytest.raises(ErrorLLM) as error:
        falso.enviar(sistema="", mensajes=[], herramientas=[])
    assert error.value is caida
    assert falso.enviar(sistema="", mensajes=[], herramientas=[]).texto == "ya volví"


def test_pide_varias_herramientas_con_id_predecibles() -> None:
    respuesta = pide_varias(
        [("contratos_extraer", {"mensaje_id": "msg-001"}), ("contratos_validar", {})],
        texto="Proceso msg-001.",
    )
    assert respuesta.texto == "Proceso msg-001."
    assert [(ll.id, ll.nombre) for ll in respuesta.llamadas] == [
        ("llamada-1", "contratos_extraer"),
        ("llamada-2", "contratos_validar"),
    ]
