"""Lectura y validación de los insumos de datos/: buzón, maestro y comerciales.

Idea central: leer NUNCA se cae. Cada función devuelve una `Lectura` con:
- `datos`: lo que se pudo leer bien,
- `problemas`: lo que falló, cada uno como **error** (dato roto) o **sugerencia**
  (dato que funciona pero se puede mejorar), con el archivo y un mensaje claro.
Así un mensaje malo no tumba el lote (principio 8): se reporta y se sigue.

Este módulo solo LEE. datos/ no se modifica nunca por código (RN6); si a un dato le
falta algo, se reporta como sugerencia para el dueño del dato.
"""

import csv
import io
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from registro_contratos.dominio.modelos import (
    COLUMNAS_MAESTRO,
    Comercial,
    Correo,
    FilaMaestro,
)

# Nombres fijos de los insumos, relativos a la raíz del proyecto.
CARPETA_DATOS = "datos"
CARPETA_BUZON = "buzon"
ARCHIVO_CORREO = "correo.json"
ARCHIVO_MAESTRO = "maestro-contratos.csv"
ARCHIVO_COMERCIALES = "comerciales.json"

NivelProblema = Literal["error", "sugerencia"]


@dataclass(frozen=True)
class Problema:
    """Algo que se encontró al leer un insumo."""

    nivel: NivelProblema  # error: el dato está roto · sugerencia: el dato es mejorable
    archivo: str  # ruta relativa a la raíz, con '/', por ejemplo datos/comerciales.json
    mensaje: str  # en español, para el dueño del dato (sin trazas técnicas)


@dataclass
class Lectura[T]:
    """Resultado de leer un insumo: lo que se leyó bien y los problemas encontrados."""

    datos: list[T] = field(default_factory=list)
    problemas: list[Problema] = field(default_factory=list)

    @property
    def errores(self) -> list[Problema]:
        return [p for p in self.problemas if p.nivel == "error"]

    @property
    def sugerencias(self) -> list[Problema]:
        return [p for p in self.problemas if p.nivel == "sugerencia"]


@dataclass
class ResumenValidacion:
    """Lo que reporta validar_datos.py: cuánto se leyó y todos los problemas."""

    correos: int
    filas_maestro: int
    comerciales: int
    problemas: list[Problema]

    @property
    def errores(self) -> list[Problema]:
        return [p for p in self.problemas if p.nivel == "error"]

    @property
    def sugerencias(self) -> list[Problema]:
        return [p for p in self.problemas if p.nivel == "sugerencia"]


# --- Mensajes de error en español ------------------------------------------------------
def describir_error_validacion(error: ValidationError) -> list[str]:
    """Convierte los errores de Pydantic (en inglés y técnicos) en frases cortas en español,
    una por campo: "valor: el valor «265.000.000» debe ser un número sin separadores…"."""
    return [_describir_detalle(detalle) for detalle in error.errors(include_url=False)]


def _describir_detalle(detalle: ErrorDetails) -> str:
    campo = ".".join(str(parte) for parte in detalle["loc"])
    tipo = detalle["type"]
    ctx = detalle.get("ctx", {})
    entrada = detalle["input"]
    if tipo == "value_error":  # nuestros propios validadores: el mensaje ya está en español
        texto = str(ctx.get("error", detalle["msg"]))
    elif tipo == "missing":
        texto = "falta este campo"
    elif tipo == "extra_forbidden":
        texto = "este campo no está en el esquema"
    elif tipo == "literal_error":
        permitidos = str(ctx.get("expected", "")).replace(" or ", " o ")
        texto = f"«{entrada}» no es un valor permitido (se espera {permitidos})"
    elif tipo == "string_too_short":
        texto = "no puede estar vacío"
    elif tipo == "string_too_long":
        texto = f"tiene {len(str(entrada))} caracteres y el máximo es {ctx.get('max_length')}"
    elif tipo == "string_pattern_mismatch":
        texto = f"«{entrada}» no tiene el formato esperado"
    elif tipo in ("greater_than_equal", "greater_than"):
        texto = f"«{entrada}» debe ser mayor o igual a {ctx.get('ge', ctx.get('gt'))}"
    elif tipo.startswith("date"):
        texto = f"«{entrada}» no es una fecha válida"
    elif tipo == "timezone_aware":
        texto = f"«{entrada}» debe incluir la zona horaria (por ejemplo -05:00)"
    elif tipo.startswith("decimal"):
        texto = f"«{entrada}» no es un número válido"
    elif tipo == "string_type":
        texto = "debe ser texto"
    elif tipo == "list_type":
        texto = "debe ser una lista"
    elif tipo == "model_type":
        texto = "debe ser un objeto JSON con sus campos"
    else:  # un caso que no traducimos todavía: se deja el mensaje original
        texto = detalle["msg"]
    return f"{campo}: {texto}" if campo else texto


# --- Utilidades de lectura -------------------------------------------------------------
def _relativa(ruta: Path, raiz: Path) -> str:
    """Ruta para mostrar: relativa a la raíz y con '/' en cualquier sistema operativo."""
    try:
        return ruta.relative_to(raiz).as_posix()
    except ValueError:
        return ruta.as_posix()


def _leer_texto(ruta: Path, raiz: Path, problemas: list[Problema]) -> str | None:
    """Lee un archivo de texto UTF-8. Si falla, agrega el error y devuelve None.
    Se lee en bytes y se decodifica para no alterar los saltos de línea.
    'utf-8-sig' tolera la marca BOM que agrega Excel al guardar un CSV."""
    archivo = _relativa(ruta, raiz)
    try:
        return ruta.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        problemas.append(Problema("error", archivo, "el archivo no existe"))
    except UnicodeDecodeError:
        problemas.append(Problema("error", archivo, "el archivo no está en UTF-8"))
    except OSError as error:
        problemas.append(Problema("error", archivo, f"no se pudo leer ({error.strerror})"))
    return None


def _leer_json(ruta: Path, raiz: Path, problemas: list[Problema]) -> object | None:
    """Lee un JSON. Si falla, agrega el error con la línea y columna, y devuelve None."""
    texto = _leer_texto(ruta, raiz, problemas)
    if texto is None:
        return None
    try:
        contenido: object = json.loads(texto)
    except json.JSONDecodeError as error:
        problemas.append(
            Problema(
                "error",
                _relativa(ruta, raiz),
                f"no es un JSON válido (línea {error.lineno}, columna {error.colno})",
            )
        )
        return None
    return contenido


def _validar[M: BaseModel](
    modelo: type[M], contenido: object, archivo: str, prefijo: str, problemas: list[Problema]
) -> M | None:
    """Valida un dato contra un modelo. Si no cumple, agrega un error por cada campo que
    falla (con el prefijo que dice dónde está, por ejemplo "línea 4") y devuelve None."""
    try:
        return modelo.model_validate(contenido)
    except ValidationError as error:
        for texto in describir_error_validacion(error):
            problemas.append(Problema("error", archivo, f"{prefijo}{texto}"))
        return None


# --- Comerciales -----------------------------------------------------------------------
def leer_comerciales(raiz: Path) -> Lectura[Comercial]:
    """Lee datos/comerciales.json: una lista de comerciales con correos únicos."""
    ruta = raiz / CARPETA_DATOS / ARCHIVO_COMERCIALES
    archivo = _relativa(ruta, raiz)
    lectura: Lectura[Comercial] = Lectura()
    contenido = _leer_json(ruta, raiz, lectura.problemas)
    if contenido is None:
        return lectura
    if not isinstance(contenido, list):
        lectura.problemas.append(Problema("error", archivo, "debe ser una lista de comerciales"))
        return lectura

    posicion_por_email: dict[str, int] = {}
    for posicion, elemento in enumerate(contenido, start=1):
        comercial = _validar(
            Comercial, elemento, archivo, f"comercial #{posicion}, ", lectura.problemas
        )
        if comercial is None:
            continue
        clave = comercial.email.lower()  # los correos no distinguen mayúsculas
        if clave in posicion_por_email:
            lectura.problemas.append(
                Problema(
                    "error",
                    archivo,
                    f"el correo {comercial.email} está repetido "
                    f"(comerciales #{posicion_por_email[clave]} y #{posicion})",
                )
            )
            continue
        posicion_por_email[clave] = posicion
        lectura.datos.append(comercial)
    return lectura


# --- Maestro ---------------------------------------------------------------------------
def leer_maestro(raiz: Path) -> Lectura[FilaMaestro]:
    """Lee datos/maestro-contratos.csv: encabezados exactos, cada fila válida y sin
    id_contrato repetido. Usa el módulo csv (no pandas) para no cambiar tipos ni formatos."""
    ruta = raiz / CARPETA_DATOS / ARCHIVO_MAESTRO
    archivo = _relativa(ruta, raiz)
    lectura: Lectura[FilaMaestro] = Lectura()
    texto = _leer_texto(ruta, raiz, lectura.problemas)
    if texto is None:
        return lectura

    # newline="" es lo que pide el módulo csv para manejar bien los saltos de línea.
    lector = csv.reader(io.StringIO(texto, newline=""))
    encabezado = next(lector, None)
    if encabezado is None:
        lectura.problemas.append(Problema("error", archivo, "el archivo está vacío"))
        return lectura
    if tuple(encabezado) != COLUMNAS_MAESTRO:
        lectura.problemas.append(Problema("error", archivo, _explicar_encabezado(encabezado)))
        return lectura  # sin los encabezados correctos no se puede saber qué es cada columna

    linea_por_id: dict[str, int] = {}
    for valores in lector:
        linea = lector.line_num  # número de línea real en el archivo (el encabezado es la 1)
        if not valores:
            lectura.problemas.append(
                Problema("sugerencia", archivo, f"la línea {linea} está vacía; se puede borrar")
            )
            continue
        if len(valores) != len(COLUMNAS_MAESTRO):
            lectura.problemas.append(
                Problema(
                    "error",
                    archivo,
                    f"la línea {linea} tiene {len(valores)} columnas y se esperan "
                    f"{len(COLUMNAS_MAESTRO)}",
                )
            )
            continue
        fila = _validar(
            FilaMaestro,
            dict(zip(COLUMNAS_MAESTRO, valores, strict=True)),
            archivo,
            f"línea {linea}, ",
            lectura.problemas,
        )
        if fila is None:
            continue
        if fila.id_contrato in linea_por_id:
            lectura.problemas.append(
                Problema(
                    "error",
                    archivo,
                    f"el id_contrato {fila.id_contrato} está repetido "
                    f"(líneas {linea_por_id[fila.id_contrato]} y {linea})",
                )
            )
            continue
        linea_por_id[fila.id_contrato] = linea
        lectura.datos.append(fila)
    return lectura


def _explicar_encabezado(encabezado: Sequence[str]) -> str:
    """Dice qué columnas faltan, cuáles sobran o si solo está mal el orden."""
    faltan = [c for c in COLUMNAS_MAESTRO if c not in encabezado]
    sobran = [c for c in encabezado if c not in COLUMNAS_MAESTRO]
    partes = []
    if faltan:
        partes.append("faltan: " + ", ".join(faltan))
    if sobran:
        partes.append("sobran: " + ", ".join(sobran))
    if not partes:
        partes.append("las columnas están, pero en otro orden")
    return "los encabezados no son los esperados (" + "; ".join(partes) + ")"


# --- Buzón -----------------------------------------------------------------------------
def leer_correo(raiz: Path, mensaje_id: str) -> Lectura[Correo]:
    """Lee un mensaje del buzón: su correo.json y que cada adjunto exista y tenga texto.

    Si el correo es válido se devuelve aunque falle un adjunto: el problema queda como
    error, y más adelante el mensaje se rechazará con su motivo (RN4)."""
    carpeta = raiz / CARPETA_DATOS / CARPETA_BUZON / mensaje_id
    ruta_correo = carpeta / ARCHIVO_CORREO
    archivo = _relativa(ruta_correo, raiz)
    lectura: Lectura[Correo] = Lectura()

    contenido = _leer_json(ruta_correo, raiz, lectura.problemas)
    if contenido is None:
        return lectura
    correo = _validar(Correo, contenido, archivo, "", lectura.problemas)
    if correo is None:
        return lectura
    if correo.id != mensaje_id:
        lectura.problemas.append(
            Problema(
                "error",
                archivo,
                f"el id «{correo.id}» no coincide con el nombre de su carpeta «{mensaje_id}»",
            )
        )
        return lectura

    for adjunto in correo.adjuntos:
        texto = _leer_texto(carpeta / adjunto, raiz, lectura.problemas)
        if texto is not None and not texto.strip():
            lectura.problemas.append(
                Problema("error", _relativa(carpeta / adjunto, raiz), "el adjunto está vacío")
            )

    # Archivos de la carpeta que el correo no menciona: no rompen nada, pero confunden.
    conocidos = {ARCHIVO_CORREO, *correo.adjuntos}
    for sobrante in sorted(p.name for p in carpeta.iterdir() if p.name not in conocidos):
        lectura.problemas.append(
            Problema(
                "sugerencia",
                _relativa(carpeta / sobrante, raiz),
                "este archivo no aparece en los adjuntos del correo",
            )
        )
    lectura.datos.append(correo)
    return lectura


def leer_adjunto(raiz: Path, mensaje_id: str, nombre: str) -> Lectura[str]:
    """Lee el texto de un adjunto. `datos` trae el texto si se pudo leer y no está vacío.
    El nombre ya viene validado por el modelo Correo (es un nombre de archivo, no una ruta)."""
    ruta = raiz / CARPETA_DATOS / CARPETA_BUZON / mensaje_id / nombre
    lectura: Lectura[str] = Lectura()
    texto = _leer_texto(ruta, raiz, lectura.problemas)
    if texto is None:
        return lectura
    if not texto.strip():
        lectura.problemas.append(Problema("error", _relativa(ruta, raiz), "el adjunto está vacío"))
        return lectura
    lectura.datos.append(texto)
    return lectura


def leer_buzon(raiz: Path) -> Lectura[Correo]:
    """Lee todos los mensajes de datos/buzon/, en orden. Un mensaje malo se reporta y no
    impide leer los demás."""
    carpeta_buzon = raiz / CARPETA_DATOS / CARPETA_BUZON
    lectura: Lectura[Correo] = Lectura()
    if not carpeta_buzon.is_dir():
        lectura.problemas.append(
            Problema("error", _relativa(carpeta_buzon, raiz), "la carpeta del buzón no existe")
        )
        return lectura

    for entrada in sorted(carpeta_buzon.iterdir()):
        if not entrada.is_dir():
            lectura.problemas.append(
                Problema(
                    "sugerencia",
                    _relativa(entrada, raiz),
                    "el buzón solo debería tener carpetas de mensajes",
                )
            )
            continue
        del_mensaje = leer_correo(raiz, entrada.name)
        lectura.datos.extend(del_mensaje.datos)
        lectura.problemas.extend(del_mensaje.problemas)
    return lectura


# --- Revisión cruzada ------------------------------------------------------------------
def revisar_cruces(
    maestro: Sequence[FilaMaestro], comerciales: Sequence[Comercial]
) -> list[Problema]:
    """Revisa el maestro contra los comerciales y contra la estructura de carpetas.
    Todo lo de aquí son sugerencias: el dato funciona, pero conviene completarlo."""
    archivo = f"{CARPETA_DATOS}/{ARCHIVO_MAESTRO}"
    nombres = {c.nombre for c in comerciales}
    problemas: list[Problema] = []
    for fila in maestro:
        if not fila.comercial:
            problemas.append(
                Problema(
                    "sugerencia",
                    archivo,
                    f"{fila.id_contrato}: no tiene comercial asignado (RN10); conviene completarlo",
                )
            )
        elif fila.comercial not in nombres:
            problemas.append(
                Problema(
                    "sugerencia",
                    archivo,
                    f"{fila.id_contrato}: el comercial «{fila.comercial}» no está en "
                    f"{CARPETA_DATOS}/{ARCHIVO_COMERCIALES}",
                )
            )
        if not _ruta_sigue_la_estructura(fila):
            problemas.append(
                Problema(
                    "sugerencia",
                    archivo,
                    f"{fila.id_contrato}: la ruta «{fila.ruta_sharepoint}» no sigue la estructura "
                    "Contratos/<año_inicio>/<cliente>/<id_contrato>.<ext>",
                )
            )
    return problemas


def _ruta_sigue_la_estructura(fila: FilaMaestro) -> bool:
    """Contratos/<año de fecha_inicio>/<carpeta del cliente>/<id_contrato>.<extensión>.
    La carpeta del cliente (el slug) se revisará cuando exista su regla (sufijos
    societarios en config/reglas.yaml, Paso 5)."""
    partes = fila.ruta_sharepoint.split("/")
    return (
        len(partes) == 4
        and partes[0] == "Contratos"
        and partes[1] == str(fila.fecha_inicio.year)
        and bool(partes[2])
        and Path(partes[3]).stem == fila.id_contrato
        and Path(partes[3]).suffix != ""
    )


# --- Todo junto ------------------------------------------------------------------------
def validar_insumos(raiz: Path) -> ResumenValidacion:
    """Lee los tres insumos y hace la revisión cruzada. Es lo que usa validar_datos.py."""
    buzon = leer_buzon(raiz)
    maestro = leer_maestro(raiz)
    comerciales = leer_comerciales(raiz)
    problemas = [*buzon.problemas, *maestro.problemas, *comerciales.problemas]
    problemas.extend(revisar_cruces(maestro.datos, comerciales.datos))
    return ResumenValidacion(
        correos=len(buzon.datos),
        filas_maestro=len(maestro.datos),
        comerciales=len(comerciales.datos),
        problemas=problemas,
    )
