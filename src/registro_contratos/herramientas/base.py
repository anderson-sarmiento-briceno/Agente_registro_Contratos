"""Contrato común de todas las herramientas: Resultado, argumentos, decorador y registro.

Cómo se usa (así se escribirán las herramientas desde el Paso 4):

    class ExtraerArgs(Argumentos):
        mensaje_id: str = Field(pattern=r"^[a-z0-9-]+$", description="Carpeta del mensaje")

    @REGISTRO.herramienta(
        nombre="contratos_extraer",
        descripcion="Extrae los datos del contrato adjunto a un mensaje.",
        argumentos=ExtraerArgs,
    )
    def extraer(args: ExtraerArgs, ctx: Contexto) -> Resultado[ContratoExtraido]:
        ...
        return exito(contrato)

Qué hace el decorador por cada herramienta:
1. la guarda en el registro, con un JSON Schema de sus argumentos (lo que verá el modelo);
2. valida los argumentos ANTES de ejecutar (un argumento malo no llega a la función);
3. atrapa cualquier excepción y la convierte en Resultado(ok=False, error=...):
   hacia afuera, una herramienta nunca lanza excepciones (principio 7);
4. deja una línea en out/log.jsonl con cada llamada (RN7), sin datos personales.
"""

import functools
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from registro_contratos.dominio.validacion import describir_error_validacion
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.errores import ErrorHerramienta
from registro_contratos.observabilidad import registrar_llamada

# Datos en formato JSON (lo que viaja al modelo como resultado de una herramienta).
# object y no Any: obliga a revisar el tipo antes de usar un valor.
Json = dict[str, object]

PATRON_NOMBRE = r"^[a-z][a-z0-9_]*$"  # contratos_extraer, contratos_leer_buzon…
MENSAJE_INESPERADO = (
    "La herramienta {nombre} tuvo un error inesperado. Quedó registrado en el log; "
    "intente de nuevo o avise al equipo técnico."
)


# --- Resultado ---------------------------------------------------------------------
class Resultado[T](BaseModel):
    """Lo que devuelve TODA herramienta: o salió bien (ok=True y data), o no (ok=False y
    un error en español, sin trazas técnicas). Nunca las dos cosas a la vez."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    data: T | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        if self.ok and self.error is not None:
            raise ValueError("un resultado ok no lleva error")
        if not self.ok and (not self.error or self.data is not None):
            raise ValueError("un resultado fallido lleva un error y no lleva data")
        return self


def exito[T](data: T) -> Resultado[T]:
    """Atajo: Resultado(ok=True, data=data)."""
    return Resultado(ok=True, data=data)


def fallo[T](error: str) -> Resultado[T]:
    """Atajo: Resultado(ok=False, error=error). El error es para la persona: claro y corto."""
    return Resultado(ok=False, error=error)


# --- Argumentos --------------------------------------------------------------------
class Argumentos(BaseModel):
    """Base de los argumentos de toda herramienta.
    extra="forbid": si el modelo inventa un argumento que no existe, es un error
    (en vez de ignorarlo en silencio)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# Para herramientas que no reciben nada (por ejemplo, contratos_leer_buzon).
# Ojo: el docstring de una clase de argumentos se vuelve la "description" del JSON Schema
# que ve el modelo; por eso aquí va un texto para el modelo y no una nota para programadores.
class SinArgumentos(Argumentos):
    """Esta herramienta no recibe argumentos."""


# --- Herramienta registrada --------------------------------------------------------
@dataclass(frozen=True)
class Herramienta:
    """Una herramienta tal como la ve el agente: nombre, descripción, esquema y cómo
    ejecutarla a partir de argumentos en JSON."""

    nombre: str
    descripcion: str
    argumentos: type[Argumentos]
    # True = el servidor no la ejecuta al pedirla: crea una confirmación pendiente que la
    # persona aprueba con un botón (HU-4, CA3). Ese mecanismo se construye en el Paso 14.
    requiere_confirmacion: bool
    _ejecutar_json: Callable[[Mapping[str, object], Contexto], Resultado[Json]]

    def esquema(self) -> Json:
        """JSON Schema de los argumentos, generado por Pydantic desde el modelo.
        Así el esquema que ve el modelo nunca se desincroniza del código."""
        return self.argumentos.model_json_schema()

    def ejecutar(self, argumentos: Mapping[str, object], ctx: Contexto) -> Resultado[Json]:
        """Ejecuta con argumentos en JSON (como llegan del modelo) y devuelve data en JSON."""
        return self._ejecutar_json(argumentos, ctx)


# --- Registro ----------------------------------------------------------------------
class Registro:
    """El catálogo de herramientas. El agente, la demo y el servidor MCP usan el mismo
    registro, así que todos ven exactamente las mismas herramientas."""

    def __init__(self) -> None:
        self._herramientas: dict[str, Herramienta] = {}

    def herramienta[A: Argumentos, D: BaseModel](
        self,
        *,
        nombre: str,
        descripcion: str,
        argumentos: type[A],
        requiere_confirmacion: bool = False,
        resumir: Callable[[D], str] | None = None,
    ) -> Callable[[Callable[[A, Contexto], Resultado[D]]], Callable[[A, Contexto], Resultado[D]]]:
        """Decorador que registra una función como herramienta.

        `resumir` (opcional) arma la frase corta del log a partir del resultado, por ejemplo
        "6 mensajes, 5 con contrato". Si no se da, el log dice solo "ok"."""

        def decorar(
            funcion: Callable[[A, Contexto], Resultado[D]],
        ) -> Callable[[A, Contexto], Resultado[D]]:
            segura = _volver_segura(funcion, nombre, resumir)
            self._agregar(
                Herramienta(
                    nombre=nombre,
                    descripcion=descripcion,
                    argumentos=argumentos,
                    requiere_confirmacion=requiere_confirmacion,
                    _ejecutar_json=_ejecutor_json(segura, nombre, argumentos),
                )
            )
            return segura

        return decorar

    def _agregar(self, herramienta: Herramienta) -> None:
        # Estos errores son de programación (se ven al arrancar), no de una llamada:
        # por eso sí se lanzan como excepción.
        if not re.fullmatch(PATRON_NOMBRE, herramienta.nombre):
            raise ValueError(f"nombre de herramienta no válido: {herramienta.nombre!r}")
        if herramienta.nombre in self._herramientas:
            raise ValueError(f"la herramienta {herramienta.nombre!r} ya está registrada")
        self._herramientas[herramienta.nombre] = herramienta

    def obtener(self, nombre: str) -> Herramienta | None:
        return self._herramientas.get(nombre)

    def todas(self) -> list[Herramienta]:
        """Todas las herramientas, en el orden en que se registraron."""
        return list(self._herramientas.values())

    def ejecutar(
        self, nombre: str, argumentos: Mapping[str, object], ctx: Contexto
    ) -> Resultado[Json]:
        """Ejecuta una herramienta por su nombre, como lo pide el modelo. Un nombre que no
        existe también es un Resultado fallido (el modelo puede equivocarse de nombre)."""
        herramienta = self.obtener(nombre)
        if herramienta is None:
            disponibles = ", ".join(self._herramientas) or "ninguna"
            error = f"la herramienta «{nombre}» no existe. Disponibles: {disponibles}"
            _registrar(ctx, nombre, _mensaje_id_de(argumentos), ok=False, resumen=error)
            return fallo(error)
        return herramienta.ejecutar(argumentos, ctx)


# El registro único del programa. Las herramientas reales (Paso 4 en adelante) se
# registran aquí; las pruebas crean registros propios para no mezclarse con él.
REGISTRO = Registro()


# --- Piezas internas del decorador -------------------------------------------------
def _volver_segura[A: Argumentos, D: BaseModel](
    funcion: Callable[[A, Contexto], Resultado[D]],
    nombre: str,
    resumir: Callable[[D], str] | None,
) -> Callable[[A, Contexto], Resultado[D]]:
    """Envuelve la función: nunca lanza excepciones y siempre deja la línea del log."""

    @functools.wraps(funcion)
    def segura(args: A, ctx: Contexto) -> Resultado[D]:
        try:
            resultado = funcion(args, ctx)
            resumen = _resumen(resultado, resumir)
        except ErrorHerramienta as error:  # error esperado: su mensaje es para la persona
            resultado = fallo(str(error))
            resumen = str(error)
        except Exception as error:
            # Error inesperado (un bug). A la persona: un mensaje claro, sin traza.
            # Al log: solo el TIPO de error, porque el mensaje podría traer datos del contrato.
            resultado = fallo(MENSAJE_INESPERADO.format(nombre=nombre))
            resumen = f"error inesperado ({type(error).__name__})"
        _registrar(ctx, nombre, _mensaje_id_de(args), ok=resultado.ok, resumen=resumen)
        return resultado

    return segura


def _resumen[D: BaseModel](resultado: Resultado[D], resumir: Callable[[D], str] | None) -> str:
    """La frase del log. Si `resumir` falla, el resultado NO cambia: la herramienta ya
    hizo su trabajo (quizá ya escribió el maestro) y decir que falló sería falso."""
    if not resultado.ok:
        return resultado.error or "error"
    if resumir is None or resultado.data is None:
        return "ok"
    try:
        return resumir(resultado.data)
    except Exception as error:
        return f"ok (no se pudo resumir: {type(error).__name__})"


def _ejecutor_json[A: Argumentos, D: BaseModel](
    segura: Callable[[A, Contexto], Resultado[D]], nombre: str, argumentos: type[A]
) -> Callable[[Mapping[str, object], Contexto], Resultado[Json]]:
    """Versión para el agente: valida los argumentos que llegan en JSON y devuelve la data
    también en JSON (lista para enviarla al modelo)."""

    def ejecutar_json(crudos: Mapping[str, object], ctx: Contexto) -> Resultado[Json]:
        try:
            args = argumentos.model_validate(crudos)
        except ValidationError as error:
            mensaje = f"argumentos no válidos para {nombre}: " + "; ".join(
                describir_error_validacion(error)
            )
            _registrar(ctx, nombre, _mensaje_id_de(crudos), ok=False, resumen=mensaje)
            return fallo(mensaje)
        resultado = segura(args, ctx)
        if not resultado.ok or resultado.data is None:
            return Resultado(ok=resultado.ok, error=resultado.error)
        # mode="json": fechas y Decimal pasan a texto, listos para json.dumps.
        return exito(resultado.data.model_dump(mode="json"))

    return ejecutar_json


def _mensaje_id_de(argumentos: object) -> str | None:
    """El mensaje_id de la llamada, si la herramienta lo recibe (para el log)."""
    if isinstance(argumentos, Mapping):
        valor = argumentos.get("mensaje_id")
    else:
        valor = getattr(argumentos, "mensaje_id", None)
    return valor if isinstance(valor, str) else None


def _registrar(
    ctx: Contexto, herramienta: str, mensaje_id: str | None, *, ok: bool, resumen: str
) -> None:
    registrar_llamada(
        ctx.ruta_log,
        herramienta=herramienta,
        sesion_id=ctx.sesion_id,
        mensaje_id=mensaje_id,
        ok=ok,
        resumen=resumen,
        nombres_sensibles=ctx.nombres_sensibles,
    )
