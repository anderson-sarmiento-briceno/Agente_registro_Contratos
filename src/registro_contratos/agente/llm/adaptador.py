"""La interfaz que cumple todo modelo de lenguaje (el "enchufe") y las definiciones de las
herramientas que se le ofrecen.

El ciclo del agente (Paso 13) recibe "algo que cumpla AdaptadorLLM": en producción es
ProveedorAnthropic; en las pruebas, ModeloFalso. Los dos tienen el mismo método `enviar`,
así que el ciclo no sabe ni le importa cuál está usando.
"""

from collections.abc import Sequence
from typing import Protocol

from registro_contratos.agente.llm.tipos import DefinicionHerramienta, Mensaje, Respuesta
from registro_contratos.herramientas.base import Registro


class AdaptadorLLM(Protocol):
    """Un modelo de lenguaje, visto desde el agente.

    Protocol quiere decir: no hace falta heredar de esta clase; basta con tener un atributo
    `modelo` y un método `enviar` con esta forma (mypy lo verifica)."""

    @property
    def modelo(self) -> str:
        """El nombre del modelo (por ejemplo, claude-haiku-5-5). Va en el log y en la demo."""
        ...

    def enviar(
        self,
        *,
        sistema: str,
        mensajes: Sequence[Mensaje],
        herramientas: Sequence[DefinicionHerramienta],
    ) -> Respuesta:
        """Manda la conversación completa y devuelve la respuesta del modelo.

        - `sistema`: el prompt de comportamiento (Paso 12). Va aparte porque es igual en
          todas las llamadas (D56) y así se puede guardar en caché.
        - `mensajes`: la conversación desde el principio; la API no recuerda nada entre
          llamadas.
        - `herramientas`: lo que el modelo puede pedir.

        Si algo falla, lanza ErrorLLM con un mensaje en español (D61)."""
        ...


def definiciones_de(registro: Registro) -> list[DefinicionHerramienta]:
    """Las herramientas del registro, tal como se le presentan al modelo.

    - El esquema sale de Pydantic (Herramienta.esquema), así que nunca se desincroniza
      del código que valida los argumentos.
    - El orden es siempre el de registro. Importa para la caché (D59): si el orden
      cambiara entre llamadas, el prefijo sería distinto y no se reutilizaría.
    - Sin modo `strict` (D62): los argumentos se validan con Pydantic al ejecutar, y un
      argumento malo vuelve al modelo como un error en español que puede corregir."""
    return [
        DefinicionHerramienta(
            nombre=herramienta.nombre,
            descripcion=herramienta.descripcion,
            esquema=herramienta.esquema(),
        )
        for herramienta in registro.todas()
    ]
