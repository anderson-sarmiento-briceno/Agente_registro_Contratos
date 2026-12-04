"""Los tipos con los que el agente habla con CUALQUIER modelo de lenguaje.

Por qué tipos propios y no los del SDK de Anthropic: el ciclo del agente (Paso 13), las
pruebas y el modelo falso solo conocen estos tipos. Si mañana se cambia de proveedor, se
escribe otro adaptador y nada más cambia (decisión D4 del plan).

Una conversación es una lista de `Mensaje`. Cada mensaje tiene un rol (usuario o asistente)
y una lista de bloques:

- `Texto`: lo que escribe la persona o lo que responde el modelo.
- `LlamadaHerramienta`: el modelo pide ejecutar una herramienta con ciertos argumentos.
- `ResultadoHerramienta`: lo que devolvió esa herramienta (va en un mensaje del usuario,
  porque así lo exige la API: el "usuario" es nuestro programa).
- `BloqueOpaco`: algo propio del proveedor que no entendemos ni tocamos, pero que hay que
  devolverle tal cual en la siguiente llamada (D57). Por ejemplo, el razonamiento interno
  de Claude: la API rechaza la llamada si ese bloque cambia o desaparece.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# "sistema" es un mensaje del operador (nuestro programa) DENTRO de la conversación, por
# ejemplo la fecha de hoy de la sesión (D70). El modelo lo trata como instrucción del
# operador, no como algo que escribió la analista, y ella no puede falsificarlo.
Rol = Literal["usuario", "asistente", "sistema"]

# Por qué terminó de responder el modelo, en nuestras palabras:
# - fin: terminó su turno (respondió a la persona).
# - herramientas: pidió una o más herramientas; hay que ejecutarlas y devolverle los resultados.
# - tope_tokens: se le acabó el espacio de respuesta (max_tokens) a mitad de camino.
# - rechazo: el modelo se negó a responder por seguridad.
# - pausa: el proveedor pausó el turno; se puede continuar reenviando la conversación.
# - contexto_lleno: la conversación ya no cabe en la memoria del modelo.
MotivoFin = Literal["fin", "herramientas", "tope_tokens", "rechazo", "pausa", "contexto_lleno"]


class _Inmutable(BaseModel):
    """Base de todos los tipos: inmutables (frozen) y sin campos de más (extra=forbid).
    Inmutables porque el historial SOLO CRECE: un mensaje ya enviado no se edita (D57)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Bloques -----------------------------------------------------------------------
class Texto(_Inmutable):
    tipo: Literal["texto"] = "texto"
    texto: str


class LlamadaHerramienta(_Inmutable):
    """El modelo pide una herramienta. `id` lo pone el proveedor y sirve para emparejar
    la llamada con su resultado."""

    tipo: Literal["llamada"] = "llamada"
    id: str
    nombre: str
    argumentos: dict[str, object]


class ResultadoHerramienta(_Inmutable):
    """La respuesta a una llamada. `contenido` es texto (normalmente el JSON del Resultado
    de la herramienta). `es_error=True` le dice al modelo que la herramienta falló."""

    tipo: Literal["resultado"] = "resultado"
    llamada_id: str
    contenido: str
    es_error: bool = False


class BloqueOpaco(_Inmutable):
    """Un bloque del proveedor que se guarda y se reenvía sin cambios (D57).
    `proveedor` evita mandarle a un proveedor los bloques de otro."""

    tipo: Literal["opaco"] = "opaco"
    proveedor: str
    datos: dict[str, object]


# El campo `tipo` dice qué clase de bloque es (así Pydantic sabe cuál construir).
Bloque = Annotated[
    Texto | LlamadaHerramienta | ResultadoHerramienta | BloqueOpaco,
    Field(discriminator="tipo"),
]


# --- Mensajes ----------------------------------------------------------------------
class Mensaje(_Inmutable):
    rol: Rol
    bloques: list[Bloque]

    @classmethod
    def del_usuario(cls, texto: str) -> "Mensaje":
        """Atajo: lo que escribe la persona. Mensaje.del_usuario("Procesa el buzón")."""
        return cls(rol="usuario", bloques=[Texto(texto=texto)])

    @classmethod
    def del_sistema(cls, texto: str) -> "Mensaje":
        """Atajo: un aviso del programa en medio de la conversación (D70). La API exige que
        vaya después de un mensaje del usuario, nunca de primero."""
        return cls(rol="sistema", bloques=[Texto(texto=texto)])

    @classmethod
    def con_resultados(cls, resultados: list[ResultadoHerramienta]) -> "Mensaje":
        """Atajo: TODOS los resultados de un turno van juntos en un solo mensaje del usuario
        (si se separan, el modelo aprende a pedir las herramientas de a una)."""
        return cls(rol="usuario", bloques=list(resultados))


# --- Respuesta del modelo ----------------------------------------------------------
class Uso(_Inmutable):
    """Tokens que gastó una llamada. Sirven para los topes de costo (Paso 13) y para ver
    si la caché funciona (D59): `cache_leida` > 0 quiere decir que se reutilizó el prefijo."""

    entrada: int = 0
    salida: int = 0
    cache_leida: int = 0
    cache_escrita: int = 0

    @property
    def total(self) -> int:
        return self.entrada + self.salida + self.cache_leida + self.cache_escrita

    def mas(self, otro: "Uso") -> "Uso":
        """La suma de dos usos (para acumular el gasto de una sesión)."""
        return Uso(
            entrada=self.entrada + otro.entrada,
            salida=self.salida + otro.salida,
            cache_leida=self.cache_leida + otro.cache_leida,
            cache_escrita=self.cache_escrita + otro.cache_escrita,
        )


class Respuesta(_Inmutable):
    """Lo que devolvió el modelo en una llamada."""

    bloques: list[Bloque]
    motivo_fin: MotivoFin
    uso: Uso
    modelo: str
    # Identificador de la solicitud en el proveedor: se anota al reportar una falla.
    id_solicitud: str | None = None

    @property
    def texto(self) -> str:
        """Todo el texto de la respuesta, unido (sin las llamadas ni los bloques opacos)."""
        return "\n".join(b.texto for b in self.bloques if isinstance(b, Texto))

    @property
    def llamadas(self) -> list[LlamadaHerramienta]:
        """Las herramientas que pidió el modelo, en el orden en que las pidió."""
        return [b for b in self.bloques if isinstance(b, LlamadaHerramienta)]

    def como_mensaje(self) -> Mensaje:
        """La respuesta como mensaje del asistente, con TODOS sus bloques (también los
        opacos), lista para agregarla al historial y reenviarla."""
        return Mensaje(rol="asistente", bloques=list(self.bloques))


# --- Herramientas que se le ofrecen al modelo --------------------------------------
class DefinicionHerramienta(_Inmutable):
    """Lo que el modelo sabe de una herramienta: nombre, para qué sirve y el JSON Schema
    de sus argumentos. Sale del registro de herramientas (adaptador.definiciones_de)."""

    nombre: str
    descripcion: str
    esquema: dict[str, object]


# --- Error ---------------------------------------------------------------------------
class ErrorLLM(Exception):
    """Falla al hablar con el modelo (D61), ya traducida al español para la persona.

    - `reintentable`: True si tiene sentido volver a intentar más tarde (sobrecarga, red);
      False si hay que arreglar algo antes (clave, nombre del modelo).
    - `causa`: palabra corta y estable para el log y las pruebas (credenciales, modelo,
      limite, sobrecarga, red, peticion, proveedor, guion…). Nunca lleva datos del contrato.
    """

    def __init__(self, mensaje: str, *, reintentable: bool, causa: str) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.reintentable = reintentable
        self.causa = causa
