"""Arma el texto que recibe el modelo como prompt del sistema (Paso 12).

Une tres piezas, en este orden y siempre igual:
1. el COMPORTAMIENTO: agente/prompt.md (qué hace el agente, en qué orden y qué nunca hace);
2. el CONOCIMIENTO: knowledge/registro-contratos.md (cómo funciona el proceso);
3. los VALORES CONFIGURADOS, generados desde config/reglas.yaml (D65): umbrales, días de
   alerta, fecha de corte, países, monedas. Así lo que sabe el modelo nunca se contradice
   con lo que hace el código: si alguien cambia reglas.yaml, esta parte cambia sola.

El conocimiento va dentro del prompt (D63), no en una herramienta para consultarlo: es
corto y, con la caché, se cobra a una décima parte en cada llamada.

El texto NO lleva la fecha de hoy ni nada que cambie entre llamadas (D66): si cambiara, la
caché del proveedor no se reutilizaría. La fecha la entrega el ciclo (Paso 13).

Cada archivo .md empieza con un encabezado con su versión (D64):

    ---
    version: 1
    fecha: 2026-12-04
    ---

El encabezado se quita antes de enviar el texto; la versión queda en `Instrucciones` para
el log y las evaluaciones (así se sabe con qué prompt se obtuvo cada resultado).
"""

import re
from datetime import date
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.reglas import Reglas, cargar_reglas, ruta_reglas
from registro_contratos.dominio.validacion import describir_error_validacion

RUTA_PROMPT = ("agente", "prompt.md")
RUTA_CONOCIMIENTO = ("knowledge", "registro-contratos.md")

# La respuesta exacta a una pregunta fuera del registro de contratos (D67). Una prueba exige
# que el prompt la contenga, y las evaluaciones del Paso 18 la buscan en las respuestas.
FRASE_FUERA_DE_ALCANCE = (
    "Solo puedo ayudarle con el registro de contratos vigentes: revisar el buzón, registrar "
    "contratos, consultar el maestro y generar las alertas."
)

# Un nombre de herramienta dentro de un texto: contratos_leer_buzon, contratos_extraer…
PATRON_HERRAMIENTA = re.compile(r"\bcontratos_[a-z_]+\b")

# El encabezado: "---" en la primera línea, luego YAML, luego otra línea "---".
_PATRON_ENCABEZADO = re.compile(r"\A---\n(?P<yaml>.*?)\n---\n", re.DOTALL)


class InstruccionesInvalidas(ValueError):
    """El prompt o el conocimiento falta o está mal escrito. Es un error de quien edita el
    archivo, así que el mensaje dice qué archivo y qué arreglar."""


class Encabezado(BaseModel):
    """Los datos del encabezado de un archivo de instrucciones."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Annotated[int, Field(ge=1)]
    fecha: date  # cuándo se cambió por última vez


class Documento(BaseModel):
    """Un archivo de instrucciones ya leído: su encabezado y su texto (sin el encabezado)."""

    model_config = ConfigDict(frozen=True)

    encabezado: Encabezado
    texto: str


class Instrucciones(BaseModel):
    """Lo que se le entrega al modelo como prompt del sistema, con sus versiones."""

    model_config = ConfigDict(frozen=True)

    prompt: Documento
    conocimiento: Documento
    version_reglas: int
    texto: str  # el texto completo que va en enviar(sistema=…)

    @property
    def version(self) -> str:
        """Las tres versiones en una línea, para el log.
        Por ejemplo: "prompt v1 · conocimiento v1 · reglas v1"."""
        return (
            f"prompt v{self.prompt.encabezado.version} · "
            f"conocimiento v{self.conocimiento.encabezado.version} · "
            f"reglas v{self.version_reglas}"
        )


def cargar_instrucciones(raiz: Path = RAIZ_PROYECTO, reglas: Reglas | None = None) -> Instrucciones:
    """Lee el prompt y el conocimiento de `raiz` y arma el texto completo.
    Si no se dan las reglas, se leen de config/reglas.yaml de la misma raíz."""
    prompt = leer_documento(raiz.joinpath(*RUTA_PROMPT))
    conocimiento = leer_documento(raiz.joinpath(*RUTA_CONOCIMIENTO))
    reglas = reglas or cargar_reglas(ruta_reglas(raiz))
    partes = [prompt.texto, conocimiento.texto, valores_configurados(reglas)]
    return Instrucciones(
        prompt=prompt,
        conocimiento=conocimiento,
        version_reglas=reglas.version,
        # Separadas por una línea "---" para que el modelo vea dónde empieza cada parte.
        texto="\n\n---\n\n".join(parte.strip() for parte in partes) + "\n",
    )


def leer_documento(ruta: Path) -> Documento:
    """Lee un archivo de instrucciones y separa su encabezado del texto."""
    nombre = "/".join(ruta.parts[-2:])  # "agente/prompt.md", para los mensajes
    try:
        contenido = ruta.read_text(encoding="utf-8").replace("\r\n", "\n")
    except FileNotFoundError as error:
        raise InstruccionesInvalidas(f"No existe el archivo {nombre}.") from error
    encontrado = _PATRON_ENCABEZADO.match(contenido)
    if encontrado is None:
        raise InstruccionesInvalidas(
            f"{nombre} debe empezar con un encabezado entre dos líneas '---' con su "
            "versión y fecha (version: 1, fecha: AAAA-MM-DD)."
        )
    try:
        encabezado = Encabezado.model_validate(yaml.safe_load(encontrado["yaml"]))
    except (yaml.YAMLError, ValidationError) as error:
        detalle = (
            "; ".join(describir_error_validacion(error))
            if isinstance(error, ValidationError)
            else "no es YAML válido"
        )
        raise InstruccionesInvalidas(
            f"El encabezado de {nombre} no es válido: {detalle}."
        ) from error
    texto = contenido[encontrado.end() :].strip()
    if not texto:
        raise InstruccionesInvalidas(f"{nombre} no tiene texto después del encabezado.")
    return Documento(encabezado=encabezado, texto=texto)


def valores_configurados(reglas: Reglas) -> str:
    """La sección "Valores configurados", escrita a partir de reglas.yaml (D65).
    Siempre en el mismo orden (el del archivo), para que el texto no cambie entre llamadas."""
    lineas = [
        f"## Valores configurados (config/reglas.yaml, versión {reglas.version})",
        "",
        f"- Empresa propia: {reglas.empresa.nombre} (identificador {reglas.empresa.nit}). "
        "En cada contrato, la otra parte es el cliente.",
        f"- Umbral de revisión: un campo con confianza menor a {reglas.umbral_revision} "
        "va a revisión.",
        f"- Similitud del objeto para considerar que es el mismo contrato del mismo cliente: "
        f"{reglas.similitud_objeto} o más.",
        f"- Alertas de vencimiento: contratos que terminan dentro de "
        f"{reglas.dias_alerta_vencimiento} días o menos.",
        f"- Fecha de corte (desde cuándo el maestro dejó de actualizarse): {reglas.fecha_corte}.",
        "- Países:",
        *(
            f"  - {codigo} · {pais.nombre}: identificador {pais.identificador}, "
            f"moneda {pais.moneda_local}"
            for codigo, pais in reglas.paises.items()
        ),
        f"- Monedas aceptadas: {', '.join(reglas.monedas)}.",
        f"- Tipos de póliza: {', '.join(reglas.tipos_poliza)}.",
    ]
    return "\n".join(lineas)


def herramientas_nombradas(texto: str) -> set[str]:
    """Los nombres de herramientas que aparecen en un texto (para las pruebas)."""
    return set(PATRON_HERRAMIENTA.findall(texto))
