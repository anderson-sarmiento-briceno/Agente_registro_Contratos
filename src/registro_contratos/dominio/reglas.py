"""Carga y valida config/reglas.yaml: las reglas del negocio que pueden cambiar.

Por qué en un archivo aparte: cambiar un umbral, agregar una ciudad o la palabra de una
moneda no debería obligar a tocar el código (sección 7 del plan). El archivo se valida al
cargarlo; si algo está mal escrito, el error dice qué y dónde, en español.

Además de cargar, este módulo responde preguntas sencillas con esas reglas:
- ¿de qué país es un identificador?   identificar_pais("RUC", "20512345678") → "PE"
- ¿qué países nombra un domicilio?     paises_por_domicilio("Quito, Ecuador") → {"EC"}
- ¿qué moneda nombra un texto?         monedas_en_texto("CIEN MIL DÓLARES") → {"USD"}
- ¿cuál es la carpeta de un cliente?   slug_cliente("Industrias Delta S.A.S.") → "industrias-delta"
"""

import re
from pathlib import Path
from typing import Annotated, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from registro_contratos.dominio.modelos import FechaIso, Moneda, Pais, TipoPoliza
from registro_contratos.dominio.texto import normalizar
from registro_contratos.dominio.validacion import describir_error_validacion

CARPETA_CONFIG = "config"
ARCHIVO_REGLAS = "reglas.yaml"
NOMBRE_PARA_MOSTRAR = f"{CARPETA_CONFIG}/{ARCHIVO_REGLAS}"

Proporcion = Annotated[float, Field(gt=0, le=1)]  # un número entre 0 (sin incluir) y 1
Palabras = Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)]


class ReglasInvalidas(ValueError):
    """config/reglas.yaml no existe, no es YAML válido o no cumple el esquema.
    `detalle` es el problema sin el nombre del archivo; el mensaje completo lo incluye."""

    def __init__(self, detalle: str) -> None:
        super().__init__(f"{NOMBRE_PARA_MOSTRAR}: {detalle}")
        self.detalle = detalle


class Empresa(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nombre: Annotated[str, Field(min_length=1)]
    nit: Annotated[str, Field(pattern=r"^\d+$")]  # sin puntos ni dígito de verificación


class ReglaPais(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nombre: Annotated[str, Field(min_length=1)]
    identificador: Annotated[str, Field(pattern=r"^[A-Z]{2,5}$")]  # NIT, RUC, RTN…
    digitos_min: Annotated[int, Field(ge=1)]
    digitos_max: Annotated[int, Field(ge=1)]
    moneda_local: Moneda
    domicilios: Palabras

    @model_validator(mode="after")
    def _rango_valido(self) -> Self:
        if self.digitos_min > self.digitos_max:
            raise ValueError(
                f"digitos_min ({self.digitos_min}) es mayor que digitos_max ({self.digitos_max})"
            )
        return self


class Reglas(BaseModel):
    """Todas las reglas configurables, ya validadas."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Annotated[int, Field(ge=1)]
    umbral_revision: Proporcion
    similitud_objeto: Proporcion
    dias_alerta_vencimiento: Annotated[int, Field(ge=1)]
    fecha_corte: FechaIso
    empresa: Empresa
    paises: dict[Pais, ReglaPais]
    monedas: dict[Moneda, Palabras]
    tipos_poliza: dict[TipoPoliza, Palabras]
    sufijos_societarios: list[Annotated[str, Field(min_length=1)]]
    # D141: palabras de monedas que NO se manejan ("pesos mexicanos", "EUR"). Si la
    # cláusula VALOR nombra una, la extracción da un error claro en vez de confundirla con
    # una permitida. Vacía por defecto, para que un reglas.yaml viejo siga sirviendo.
    otras_monedas: list[Annotated[str, Field(min_length=1)]] = []

    @model_validator(mode="after")
    def _coherencia(self) -> Self:
        """Reglas entre secciones: la moneda de cada país debe estar en `monedas`, y dos
        países con la misma sigla no pueden tener rangos de dígitos que se crucen (si se
        cruzaran, un mismo número podría ser de dos países)."""
        for codigo, pais in self.paises.items():
            if pais.moneda_local not in self.monedas:
                raise ValueError(
                    f"paises.{codigo}.moneda_local es {pais.moneda_local}, "
                    "que no está en la sección monedas"
                )
        codigos = list(self.paises)
        for i, primero in enumerate(codigos):
            for segundo in codigos[i + 1 :]:
                a, b = self.paises[primero], self.paises[segundo]
                if a.identificador == b.identificador and _se_cruzan(a, b):
                    raise ValueError(
                        f"{primero} y {segundo} usan {a.identificador} con rangos de dígitos "
                        f"que se cruzan ({a.digitos_min}-{a.digitos_max} y "
                        f"{b.digitos_min}-{b.digitos_max})"
                    )
        # Una palabra no puede ser de una moneda permitida y de una que no se maneja.
        permitidas = {normalizar(p) for palabras in self.monedas.values() for p in palabras}
        for palabra in self.otras_monedas:
            if normalizar(palabra) in permitidas:
                raise ValueError(
                    f"otras_monedas incluye «{palabra}», que ya es de una moneda permitida"
                )
        return self

    @property
    def siglas_identificador(self) -> list[str]:
        """Las siglas distintas, en orden: ["NIT", "RUC", "RTN"]."""
        return list(dict.fromkeys(p.identificador for p in self.paises.values()))


def _se_cruzan(a: ReglaPais, b: ReglaPais) -> bool:
    return a.digitos_min <= b.digitos_max and b.digitos_min <= a.digitos_max


# --- Cargar --------------------------------------------------------------------------
def ruta_reglas(raiz: Path) -> Path:
    return raiz / CARPETA_CONFIG / ARCHIVO_REGLAS


def cargar_reglas(ruta: Path) -> Reglas:
    """Lee y valida el archivo. Lanza ReglasInvalidas con un mensaje claro si algo falla.

    Se usa yaml.safe_load (y nunca yaml.load): safe_load solo crea textos, números,
    listas y fechas; nunca ejecuta código escrito dentro del archivo."""
    try:
        texto = ruta.read_bytes().decode("utf-8")
    except FileNotFoundError as error:
        raise ReglasInvalidas("el archivo no existe") from error
    except (OSError, UnicodeDecodeError) as error:
        raise ReglasInvalidas(f"no se pudo leer ({type(error).__name__})") from error
    try:
        contenido: object = yaml.safe_load(texto)
    except yaml.YAMLError as error:
        marca = getattr(error, "problem_mark", None)
        donde = f" (línea {marca.line + 1})" if marca is not None else ""
        raise ReglasInvalidas(f"no es un YAML válido{donde}") from error
    try:
        return Reglas.model_validate(contenido)
    except ValidationError as error:
        raise ReglasInvalidas("; ".join(describir_error_validacion(error))) from error


# --- Preguntas con las reglas --------------------------------------------------------
def identificar_pais(reglas: Reglas, sigla: str, digitos: str) -> Pais | None:
    """El país de un identificador según su sigla y cuántos dígitos tiene.
    `digitos` va sin puntos ni dígito de verificación (eso lo limpia la extracción).
    Devuelve None si ningún país coincide."""
    sigla = normalizar(sigla)
    for codigo, pais in reglas.paises.items():
        if pais.identificador == sigla and pais.digitos_min <= len(digitos) <= pais.digitos_max:
            return codigo
    return None


def paises_por_domicilio(reglas: Reglas, texto: str) -> set[Pais]:
    """Los países cuyas palabras de domicilio (país o ciudad) aparecen en el texto."""
    return {
        codigo
        for codigo, pais in reglas.paises.items()
        if any(_contiene_palabra(texto, palabra) for palabra in pais.domicilios)
    }


def monedas_en_texto(reglas: Reglas, texto: str) -> set[Moneda]:
    """Las monedas que nombra el texto ("pesos", "USD", "soles"…). Puede haber varias:
    elegir la correcta es trabajo de la extracción (Paso 6)."""
    return {
        codigo
        for codigo, palabras in reglas.monedas.items()
        if any(_contiene_palabra(texto, palabra) for palabra in palabras)
    }


def otras_monedas_en_texto(reglas: Reglas, texto: str) -> list[str]:
    """Las monedas que NO se manejan y que nombra el texto (D141): ["pesos mexicanos"]."""
    return [p for p in reglas.otras_monedas if _contiene_palabra(texto, p)]


def tipos_poliza_en_texto(reglas: Reglas, texto: str) -> list[TipoPoliza]:
    """Los tipos de póliza que nombra el texto, en el orden de reglas.yaml."""
    return [
        tipo
        for tipo, palabras in reglas.tipos_poliza.items()
        if any(_contiene_palabra(texto, palabra) for palabra in palabras)
    ]


def _contiene_palabra(texto: str, palabra: str) -> bool:
    """¿Aparece la palabra completa? "SOLES" sí está en "MIL SOLES (PEN…)", pero "LIMA"
    no está en "LIMAR". No importan mayúsculas ni tildes. Se usa (?<!\\w) y (?!\\w) en vez
    de \\b porque algunas palabras terminan en signo ("S/", "US$")."""
    patron = rf"(?<!\w){re.escape(normalizar(palabra))}(?!\w)"
    return re.search(patron, normalizar(texto)) is not None


def slug_cliente(reglas: Reglas, nombre: str) -> str:
    """La carpeta del cliente: minúsculas, sin tildes, palabras unidas con '-' y sin el
    sufijo societario. "Industrias Delta S.A.S." e "INDUSTRIAS DELTA SAS" dan lo mismo:
    "industrias-delta" (D7 del plan: el mismo cliente escrito de dos formas)."""
    return "-".join(_quitar_sufijos(reglas, _palabras_sin_puntos(nombre))).lower()


def tiene_sufijo_societario(reglas: Reglas, nombre: str) -> bool:
    """¿El nombre termina en un sufijo societario? "Distribuidora Caribe S.A.S." → sí;
    "Ernesto Villalba Cano" → no. Sirve para distinguir una empresa de una persona."""
    palabras = _palabras_sin_puntos(nombre)
    return _quitar_sufijos(reglas, palabras) != palabras


def _quitar_sufijos(reglas: Reglas, palabras: list[str]) -> list[str]:
    """Quita los sufijos societarios del final. Nunca deja el nombre vacío."""
    # Primero los sufijos más largos: así "S.A.S." se quita entero y no queda una "S" suelta.
    sufijos = sorted(
        (_palabras_sin_puntos(s) for s in reglas.sufijos_societarios), key=len, reverse=True
    )
    quitado = True
    while quitado:  # se repite por si hay dos sufijos seguidos ("… S.A. E.S.P.")
        quitado = False
        for sufijo in sufijos:
            if sufijo and len(palabras) > len(sufijo) and palabras[-len(sufijo) :] == sufijo:
                palabras = palabras[: -len(sufijo)]
                quitado = True
                break
    return palabras


def _palabras_sin_puntos(texto: str) -> list[str]:
    """ "S. de R.L." → ["S", "DE", "RL"]: sin tildes, sin puntos y separado en palabras."""
    return re.findall(r"[A-Z0-9]+", normalizar(texto).replace(".", ""))
