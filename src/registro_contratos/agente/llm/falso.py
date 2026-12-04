"""Un modelo de lenguaje FALSO para las pruebas: gratis, sin red y siempre igual.

Recibe un guion (la lista de respuestas que dará, en orden) y, cada vez que se le llama,
devuelve la siguiente. Además anota todo lo que se le envió, para que las pruebas puedan
revisar, por ejemplo, que el ciclo le devolvió el resultado de la herramienta correcta.

Ejemplo (así lo usarán las pruebas del ciclo, Paso 13):

    falso = ModeloFalso([
        pide("contratos_leer_buzon", {}),
        responde("Hay 6 mensajes pendientes."),
    ])
    falso.enviar(sistema="…", mensajes=[Mensaje.del_usuario("¿Qué hay?")], herramientas=[])
    # → la primera vez pide contratos_leer_buzon; la segunda responde el texto.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from registro_contratos.agente.llm.tipos import (
    DefinicionHerramienta,
    ErrorLLM,
    LlamadaHerramienta,
    Mensaje,
    Respuesta,
    Texto,
    Uso,
)

MODELO_FALSO = "modelo-falso"


@dataclass(frozen=True)
class Envio:
    """Lo que recibió el modelo falso en una llamada (para revisarlo en las pruebas)."""

    sistema: str
    mensajes: tuple[Mensaje, ...]
    herramientas: tuple[DefinicionHerramienta, ...]


class ModeloFalso:
    """Cumple AdaptadorLLM devolviendo las respuestas del guion, en orden.
    Un elemento del guion también puede ser un ErrorLLM: en ese turno se lanza, para
    probar que el ciclo sobrevive a una falla del modelo."""

    def __init__(self, guion: Sequence[Respuesta | ErrorLLM]) -> None:
        self._guion = list(guion)
        self.envios: list[Envio] = []

    @property
    def modelo(self) -> str:
        return MODELO_FALSO

    @property
    def pendientes(self) -> int:
        """Cuántas respuestas del guion quedan sin usar (una prueba puede exigir 0)."""
        return len(self._guion) - len(self.envios)

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        turno = len(self.envios)
        if turno >= len(self._guion):
            # Se acabó el guion: el código llamó al modelo más veces de las esperadas.
            raise ErrorLLM(
                f"El modelo falso no tiene una respuesta para la llamada {turno + 1}: el guion "
                f"tiene {len(self._guion)}.",
                reintentable=False,
                causa="guion",
            )
        # Se guarda una copia (tuplas): si después se agregan mensajes a la lista original,
        # el registro de lo que se envió en ESTA llamada no cambia.
        self.envios.append(Envio(sistema, tuple(mensajes), tuple(herramientas)))
        siguiente = self._guion[turno]
        if isinstance(siguiente, ErrorLLM):
            raise siguiente
        return siguiente


# --- Atajos para escribir guiones ----------------------------------------------------
def responde(texto: str) -> Respuesta:
    """El modelo termina su turno con este texto."""
    return Respuesta(
        bloques=[Texto(texto=texto)], motivo_fin="fin", uso=_USO_FALSO, modelo=MODELO_FALSO
    )


def pide(
    nombre: str, argumentos: dict[str, object] | None = None, *, texto: str = ""
) -> Respuesta:
    """El modelo pide UNA herramienta (con un texto previo opcional, como hace Claude)."""
    return pide_varias([(nombre, argumentos or {})], texto=texto)


def pide_varias(
    llamadas: Sequence[tuple[str, dict[str, object]]], *, texto: str = ""
) -> Respuesta:
    """El modelo pide varias herramientas en el mismo turno. Los id son predecibles
    (llamada-1, llamada-2…) para poder escribirlos en las pruebas."""
    bloques: list[Texto | LlamadaHerramienta] = [Texto(texto=texto)] if texto else []
    bloques += [
        LlamadaHerramienta(id=f"llamada-{n}", nombre=nombre, argumentos=argumentos)
        for n, (nombre, argumentos) in enumerate(llamadas, start=1)
    ]
    return Respuesta(
        bloques=list(bloques), motivo_fin="herramientas", uso=_USO_FALSO, modelo=MODELO_FALSO
    )


# Un gasto fijo y pequeño, para poder probar los topes de tokens del Paso 13.
_USO_FALSO = Uso(entrada=100, salida=20)
