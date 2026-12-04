"""Pruebas del contrato común de herramientas, con una herramienta de ejemplo.

La herramienta de ejemplo vive SOLO aquí, en un registro propio: el registro real
(REGISTRO) no la ve, así que el modelo nunca la recibirá."""

import json
from datetime import date
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field, ValidationError

from registro_contratos.herramientas.base import (
    Argumentos,
    Registro,
    Resultado,
    SinArgumentos,
    exito,
)
from registro_contratos.herramientas.contexto import Aprobacion, Contexto
from registro_contratos.herramientas.errores import ErrorHerramienta, RutaNoPermitida
from registro_contratos.observabilidad import enmascarar

HOY = date(2026, 9, 3)  # fecha fija de las pruebas (RN8)
REPRESENTANTE = "Ernesto Villalba Cano"  # un nombre de persona: nunca debe llegar al log


class SaludoArgs(Argumentos):
    mensaje_id: str = Field(pattern=r"^[a-z0-9-]+$", description="Carpeta del mensaje")
    falla: Literal["no", "esperado", "inesperado", "al_resumir"] = "no"


class Saludo(BaseModel):
    mensaje_id: str
    fecha: date
    representante: str


def _resumir(saludo: Saludo) -> str:
    if saludo.mensaje_id == "msg-resumen-roto":
        raise KeyError("x")
    return f"saludo a {saludo.representante} por {saludo.mensaje_id}"


registro = Registro()


@registro.herramienta(
    nombre="prueba_saludar",
    descripcion="Herramienta de ejemplo para las pruebas.",
    argumentos=SaludoArgs,
    resumir=_resumir,
)
def saludar(args: SaludoArgs, ctx: Contexto) -> Resultado[Saludo]:
    if args.falla == "esperado":
        raise ErrorHerramienta(f"el mensaje {args.mensaje_id} no existe en el buzón")
    if args.falla == "inesperado":
        # Un bug cuyo mensaje trae datos del contrato: no debe llegar ni a la persona ni al log.
        raise RuntimeError(f"falló con {REPRESENTANTE}, NIT 800222333")
    ctx.nombres_sensibles.add(REPRESENTANTE)  # así lo haría la extracción
    return exito(Saludo(mensaje_id=args.mensaje_id, fecha=ctx.hoy, representante=REPRESENTANTE))


@registro.herramienta(
    nombre="prueba_confirmar",
    descripcion="Ejemplo de herramienta que pide aprobación humana.",
    argumentos=SinArgumentos,
    requiere_confirmacion=True,
    describir=lambda _args, _ctx: "Se confirmará algo.",
)
def confirmar(args: SinArgumentos, ctx: Contexto) -> Resultado[Saludo]:
    return exito(Saludo(mensaje_id="x", fecha=ctx.hoy, representante="-"))


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    return Contexto(raiz=tmp_path, hoy=HOY, sesion_id="sesion-1")


def _log(ctx: Contexto) -> list[dict[str, object]]:
    texto = ctx.ruta_log.read_text(encoding="utf-8")
    return [json.loads(linea) for linea in texto.splitlines()]


# --- Llamadas que salen bien ----------------------------------------------------------
def test_llamada_directa_devuelve_el_modelo_tipado(ctx: Contexto) -> None:
    resultado = saludar(SaludoArgs(mensaje_id="msg-001"), ctx)
    assert resultado.ok and resultado.data is not None
    assert resultado.data.fecha == HOY  # usa la fecha inyectada, no el reloj


def test_cada_llamada_deja_su_linea_en_el_log(ctx: Contexto) -> None:
    saludar(SaludoArgs(mensaje_id="msg-001"), ctx)
    [linea] = _log(ctx)
    assert linea["evento"] == "llamada_herramienta"
    assert linea["herramienta"] == "prueba_saludar"
    assert linea["sesion_id"] == "sesion-1"
    assert linea["mensaje_id"] == "msg-001"
    assert linea["ok"] is True
    assert str(linea["ts"]).endswith("Z")  # hora en UTC


def test_el_log_no_guarda_nombres_de_personas(ctx: Contexto) -> None:
    saludar(SaludoArgs(mensaje_id="msg-001"), ctx)
    assert _log(ctx)[0]["resumen"] == "saludo a [persona] por msg-001"
    assert REPRESENTANTE not in ctx.ruta_log.read_text(encoding="utf-8")


def test_ejecutar_desde_json_devuelve_json(ctx: Contexto) -> None:
    # Así llamará el agente: nombre + argumentos en JSON → data en JSON.
    resultado = registro.ejecutar("prueba_saludar", {"mensaje_id": "msg-002"}, ctx)
    assert resultado.ok
    assert resultado.data == {
        "mensaje_id": "msg-002",
        "fecha": "2026-09-03",  # la fecha ya viene como texto, lista para el modelo
        "representante": REPRESENTANTE,
    }


# --- Argumentos malos --------------------------------------------------------------
@pytest.mark.parametrize(
    ("argumentos", "esperado"),
    [
        ({"mensaje_id": "../../datos"}, "mensaje_id: «../../datos» no tiene el formato esperado"),
        ({}, "mensaje_id: falta este campo"),
        ({"mensaje_id": "msg-001", "borrar": True}, "borrar: este campo no está en el esquema"),
    ],
)
def test_argumentos_malos_no_llegan_a_la_funcion(
    ctx: Contexto, argumentos: dict[str, object], esperado: str
) -> None:
    resultado = registro.ejecutar("prueba_saludar", argumentos, ctx)
    assert not resultado.ok
    assert resultado.error == f"argumentos no válidos para prueba_saludar: {esperado}"
    assert _log(ctx)[0]["ok"] is False


def test_herramienta_que_no_existe(ctx: Contexto) -> None:
    resultado = registro.ejecutar("contratos_borrar_todo", {}, ctx)
    assert not resultado.ok
    assert resultado.error == (
        "la herramienta «contratos_borrar_todo» no existe. "
        "Disponibles: prueba_saludar, prueba_confirmar"
    )
    assert _log(ctx)[0]["herramienta"] == "contratos_borrar_todo"


# --- Errores dentro de la herramienta ----------------------------------------------
def test_error_esperado_llega_con_su_mensaje(ctx: Contexto) -> None:
    resultado = saludar(SaludoArgs(mensaje_id="msg-099", falla="esperado"), ctx)
    assert resultado == Resultado(ok=False, error="el mensaje msg-099 no existe en el buzón")


def test_error_inesperado_nunca_sale_como_excepcion(ctx: Contexto) -> None:
    resultado = saludar(SaludoArgs(mensaje_id="msg-001", falla="inesperado"), ctx)
    assert not resultado.ok
    assert resultado.error is not None
    assert "error inesperado" in resultado.error
    assert REPRESENTANTE not in resultado.error  # a la persona no le llega el detalle técnico
    linea = _log(ctx)[0]
    assert linea["resumen"] == "error inesperado (RuntimeError)"
    texto_log = ctx.ruta_log.read_text(encoding="utf-8")
    assert REPRESENTANTE not in texto_log and "800222333" not in texto_log


def test_si_falla_el_resumen_la_herramienta_sigue_ok(ctx: Contexto) -> None:
    resultado = saludar(SaludoArgs(mensaje_id="msg-resumen-roto"), ctx)
    assert resultado.ok
    assert _log(ctx)[0]["resumen"] == "ok (no se pudo resumir: KeyError)"


def test_si_no_se_puede_escribir_el_log_la_herramienta_sigue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archivo = tmp_path / "no-es-carpeta"
    archivo.write_text("x", encoding="utf-8")
    ctx = Contexto(raiz=tmp_path, hoy=HOY, carpeta_out=archivo)  # out/ es un archivo: falla
    assert saludar(SaludoArgs(mensaje_id="msg-001"), ctx).ok
    assert "no se pudo escribir el log" in capsys.readouterr().err


# --- Registro y esquema ------------------------------------------------------------
def test_el_esquema_sale_del_modelo_de_argumentos() -> None:
    herramienta = registro.obtener("prueba_saludar")
    assert herramienta is not None
    esquema = herramienta.esquema()
    assert esquema["required"] == ["mensaje_id"]
    assert esquema["additionalProperties"] is False
    propiedades = esquema["properties"]
    assert isinstance(propiedades, dict)
    assert propiedades["mensaje_id"]["description"] == "Carpeta del mensaje"


def test_marca_de_confirmacion_humana() -> None:
    saludar_h = registro.obtener("prueba_saludar")
    confirmar_h = registro.obtener("prueba_confirmar")
    assert saludar_h is not None and confirmar_h is not None
    assert not saludar_h.requiere_confirmacion
    assert confirmar_h.requiere_confirmacion


def test_orden_de_registro() -> None:
    assert [h.nombre for h in registro.todas()] == ["prueba_saludar", "prueba_confirmar"]


def test_nombre_repetido_o_mal_escrito_falla_al_arrancar() -> None:
    otro = Registro()
    decorador = otro.herramienta(nombre="x", descripcion="d", argumentos=SinArgumentos)
    decorador(confirmar)
    with pytest.raises(ValueError, match="ya está registrada"):
        decorador(confirmar)
    with pytest.raises(ValueError, match="no válido"):
        otro.herramienta(nombre="Borrar Todo", descripcion="d", argumentos=SinArgumentos)(
            confirmar
        )


def test_requiere_confirmacion_sin_tarjeta_falla_al_arrancar() -> None:
    otro = Registro()
    with pytest.raises(ValueError, match="describir"):
        otro.herramienta(
            nombre="y", descripcion="d", argumentos=SinArgumentos, requiere_confirmacion=True
        )(confirmar)


# --- El candado de la aprobación (Paso 14, D77) ------------------------------------
class ValorArgs(Argumentos):
    valor: str


registro_candado = Registro()
ESCRITOS: list[str] = []  # lo que la herramienta de ejemplo llegó a "escribir"


@registro_candado.herramienta(
    nombre="prueba_escribir",
    descripcion="Escribe un valor si la persona lo aprueba.",
    argumentos=ValorArgs,
    requiere_confirmacion=True,
    describir=lambda args, _ctx: f"Se escribirá «{args.valor}».",
)
def escribir(args: ValorArgs, ctx: Contexto) -> Resultado[Saludo]:
    ESCRITOS.append(args.valor)
    return exito(Saludo(mensaje_id="x", fecha=ctx.hoy, representante="-"))


@pytest.fixture
def escritos() -> list[str]:
    ESCRITOS.clear()
    return ESCRITOS


def test_sin_aprobacion_no_se_ejecuta(ctx: Contexto, escritos: list[str]) -> None:
    resultado = registro_candado.ejecutar("prueba_escribir", {"valor": "0"}, ctx)
    assert resultado.error == (
        "prueba_escribir necesita que la analista apruebe esta acción exacta con el botón "
        "Aprobar; sin esa aprobación no se ejecutó."
    )
    assert escritos == []
    assert _log(ctx)[0]["ok"] is False  # el intento queda en el log


def test_con_aprobacion_se_ejecuta_una_sola_vez(ctx: Contexto, escritos: list[str]) -> None:
    assert registro_candado.ejecutar_aprobada("prueba_escribir", {"valor": "0"}, ctx).ok
    assert escritos == ["0"]
    assert ctx.aprobacion is None  # la aprobación se gastó
    # La misma llamada otra vez, sin aprobar: no se ejecuta.
    assert not registro_candado.ejecutar("prueba_escribir", {"valor": "0"}, ctx).ok
    assert escritos == ["0"]


def test_la_aprobacion_es_para_esos_argumentos_exactos(
    ctx: Contexto, escritos: list[str]
) -> None:
    ctx.aprobacion = Aprobacion(herramienta="prueba_escribir", argumentos={"valor": "0"})
    resultado = registro_candado.ejecutar("prueba_escribir", {"valor": "999"}, ctx)
    assert not resultado.ok and escritos == []
    assert ctx.aprobacion is None  # tampoco queda viva para un segundo intento


def test_la_aprobacion_es_para_esa_herramienta(ctx: Contexto, escritos: list[str]) -> None:
    ctx.aprobacion = Aprobacion(herramienta="otra", argumentos={"valor": "0"})
    assert not registro_candado.ejecutar("prueba_escribir", {"valor": "0"}, ctx).ok
    assert escritos == []


def test_la_llamada_directa_tambien_tiene_candado(ctx: Contexto, escritos: list[str]) -> None:
    # Ni siquiera llamando a la función de Python se salta el candado.
    assert not escribir(ValorArgs(valor="0"), ctx).ok
    assert escritos == []


def test_describir_arma_la_tarjeta_sin_ejecutar(ctx: Contexto, escritos: list[str]) -> None:
    herramienta = registro_candado.obtener("prueba_escribir")
    assert herramienta is not None
    assert herramienta.describir({"valor": "0"}, ctx) == Resultado(
        ok=True, data="Se escribirá «0»."
    )
    malo = herramienta.describir({"valor": 5}, ctx)
    assert malo.error is not None and malo.error.startswith("argumentos no válidos")
    assert escritos == []
    assert not ctx.ruta_log.exists()  # describir no ejecuta nada, así que no deja log


def test_resultado_coherente() -> None:
    with pytest.raises(ValidationError):
        Resultado[int](ok=True, error="x")
    with pytest.raises(ValidationError):
        Resultado[int](ok=False)  # un fallo siempre dice por qué
    with pytest.raises(ValidationError):
        Resultado[int](ok=False, data=1, error="x")


# --- Contexto y rutas --------------------------------------------------------------
def test_rutas_dentro_de_datos_y_out(ctx: Contexto) -> None:
    assert ctx.ruta_datos("buzon", "msg-001") == (ctx.raiz / "datos/buzon/msg-001").resolve()
    assert ctx.ruta_out("extracciones", "msg-001.json").is_relative_to(ctx.raiz.resolve() / "out")


@pytest.mark.parametrize(
    "partes", [("..", "out", "x"), ("buzon", "..", "..", "secreto"), ("C:/Windows",), ("/etc",)]
)
def test_rutas_que_se_salen_se_rechazan(ctx: Contexto, partes: tuple[str, ...]) -> None:
    with pytest.raises(RutaNoPermitida, match="se sale de la carpeta datos/"):
        ctx.ruta_datos(*partes)


def test_out_tampoco_deja_salir(ctx: Contexto) -> None:
    with pytest.raises(RutaNoPermitida, match="se sale de la carpeta out/"):
        ctx.ruta_out("..", "datos", "maestro-contratos.csv")


def test_ruta_que_se_sale_dentro_de_una_herramienta_es_un_fallo(ctx: Contexto) -> None:
    # RutaNoPermitida es un ErrorHerramienta: llega como fallo claro, no como excepción.
    registro_rutas = Registro()

    @registro_rutas.herramienta(nombre="leer", descripcion="d", argumentos=SinArgumentos)
    def leer(args: SinArgumentos, ctx: Contexto) -> Resultado[Saludo]:
        ctx.ruta_datos("..", ".env")
        return exito(Saludo(mensaje_id="x", fecha=ctx.hoy, representante="-"))

    resultado = leer(SinArgumentos(), ctx)
    assert resultado == Resultado(ok=False, error="la ruta «../.env» se sale de la carpeta datos/")


# --- Enmascarado -------------------------------------------------------------------
def test_enmascarar_correos_y_nombres() -> None:
    texto = "Lo envió lgomez@periferia-ficticia.com; firma ERNESTO VILLALBA CANO y Ernesto."
    assert enmascarar(texto, [REPRESENTANTE, "Ernesto"]) == (
        "Lo envió l***@periferia-ficticia.com; firma [persona] y [persona]."
    )


def test_resumen_largo_se_recorta(ctx: Contexto) -> None:
    registro_largo = Registro()

    @registro_largo.herramienta(
        nombre="larga", descripcion="d", argumentos=SinArgumentos, resumir=lambda _: "x" * 1000
    )
    def larga(args: SinArgumentos, ctx: Contexto) -> Resultado[Saludo]:
        return exito(Saludo(mensaje_id="x", fecha=ctx.hoy, representante="-"))

    larga(SinArgumentos(), ctx)
    assert len(str(_log(ctx)[0]["resumen"])) == 300
