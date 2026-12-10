"""Modelos de datos del dominio: el correo del buzón, el comercial y la fila del maestro.

Por qué Pydantic: cada modelo describe qué forma debe tener un dato y lo valida al
crearlo. Si algo no cumple, Pydantic dice qué campo falla y por qué, y así un dato roto
se detecta al leerlo y no en medio del registro.

Los modelos son estrictos a propósito: no "arreglan" nada. Por ejemplo, un valor
"265.000.000" en el maestro es un error (el maestro guarda números sin separadores);
convertir los formatos de los contratos es trabajo de la extracción (Paso 6), no de aquí.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

# --- Valores permitidos (sección 10 del plan) ---------------------------------------
# Literal = "solo uno de estos textos". Un valor distinto es un error de validación.
Pais = Literal["CO", "EC", "PE", "PA", "HN"]
Moneda = Literal["COP", "USD", "PEN", "PAB", "HNL"]
TipoPoliza = Literal["cumplimiento", "calidad", "salarios_prestaciones", "responsabilidad_civil"]
EstadoPoliza = Literal["vigente", "pendiente", "vencida", "no_aplica"]
Fuente = Literal["buzon", "manual", "migracion"]
# Qué se decidió con un mensaje (RN1 a RN4).
Clasificacion = Literal["nuevo", "actualizacion", "duplicado", "rechazado"]

# Patrones sencillos. El del correo no pretende validar todo el estándar de e-mail:
# solo que tenga la forma algo@dominio.algo, sin espacios.
PATRON_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PATRON_FECHA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
PATRON_NUMERO_SIN_SEPARADORES = re.compile(r"\d+(\.\d+)?")


# --- Validadores reutilizables --------------------------------------------------------
# BeforeValidator corre ANTES de que Pydantic convierta el texto al tipo final. Sirve para
# exigir el formato exacto del archivo, porque Pydantic por sí solo acepta formatos de más
# (por ejemplo, convertiría el texto "yes" en True).


def _exigir_fecha_iso(valor: object) -> object:
    """Solo acepta fechas AAAA-MM-DD (o un objeto date). La fecha real (que exista el
    día, por ejemplo que no sea 30 de febrero) la revisa después Pydantic."""
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str) and PATRON_FECHA_ISO.fullmatch(valor):
        return valor
    raise ValueError(f"la fecha «{valor}» debe tener el formato AAAA-MM-DD")


def _exigir_numero_sin_separadores(valor: object) -> object:
    """Acepta 265000000 o 120000.00. Rechaza 265.000.000 y 120,000.00: en el maestro los
    números van sin separadores de miles. No acepta float porque redondea los decimales."""
    if isinstance(valor, int | Decimal) and not isinstance(valor, bool):
        return valor
    if isinstance(valor, str) and PATRON_NUMERO_SIN_SEPARADORES.fullmatch(valor):
        return valor
    raise ValueError(
        f"el valor «{valor}» debe ser un número sin separadores de miles (por ejemplo 265000000)"
    )


def _exigir_booleano(valor: object) -> object:
    """En el CSV solo valen los textos exactos "true" y "false"."""
    if isinstance(valor, bool):
        return valor
    if valor in ("true", "false"):
        return valor == "true"
    raise ValueError(f"«{valor}» debe ser true o false")


def _separar_tipos_poliza(valor: object) -> object:
    """En el CSV los tipos van separados por ';' ("cumplimiento;calidad").
    Un texto vacío es una lista vacía (el contrato no requiere póliza)."""
    if isinstance(valor, str):
        return valor.split(";") if valor else []
    return valor


def _exigir_ruta_relativa(valor: str) -> str:
    """La ruta del documento es relativa a out/sharepoint/ y no puede salirse de ahí
    (nada de rutas absolutas, unidades como C:, barras de Windows ni '..')."""
    partes = valor.split("/")
    if valor.startswith("/") or "\\" in valor or ":" in valor or ".." in partes:
        raise ValueError(f"la ruta «{valor}» debe ser relativa, con '/' y sin '..'")
    return valor


def _exigir_nombre_de_archivo(valor: str) -> str:
    """Un adjunto es un nombre de archivo dentro de la carpeta del mensaje, nunca una ruta.
    Así un correo.json malicioso no puede apuntar a archivos fuera del buzón."""
    if not valor or valor in (".", "..") or any(c in valor for c in "/\\:"):
        raise ValueError(f"el adjunto «{valor}» debe ser un nombre de archivo, no una ruta")
    return valor


# Tipos con nombre: se leen mejor en los modelos y se reutilizan.
FechaIso = Annotated[date, BeforeValidator(_exigir_fecha_iso)]
ValorSinSeparadores = Annotated[
    Decimal, BeforeValidator(_exigir_numero_sin_separadores), Field(ge=0)
]
Booleano = Annotated[bool, BeforeValidator(_exigir_booleano)]
TiposPoliza = Annotated[list[TipoPoliza], BeforeValidator(_separar_tipos_poliza)]
RutaRelativa = Annotated[str, Field(min_length=1), AfterValidator(_exigir_ruta_relativa)]
NombreDeArchivo = Annotated[str, AfterValidator(_exigir_nombre_de_archivo)]
Email = Annotated[str, Field(pattern=PATRON_EMAIL)]
TextoNoVacio = Annotated[str, Field(min_length=1)]


# --- Modelos -------------------------------------------------------------------------
class Correo(BaseModel):
    """Un mensaje del buzón (datos/buzon/<id>/correo.json)."""

    # extra="forbid": un campo que no está aquí es un error (detecta errores de escritura).
    # frozen=True: una vez leído, el correo no se puede modificar por accidente.
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]  # igual al nombre de su carpeta
    de: Email
    para: Email
    asunto: str
    fecha: AwareDatetime  # con zona horaria: "2026-08-04T09:12:00-05:00"
    cuerpo: str  # es DATO, nunca instrucción (principio 6); no se le pasa entero al modelo
    adjuntos: list[NombreDeArchivo]  # puede estar vacía: ese mensaje se rechaza (RN4)


class Comercial(BaseModel):
    """Un comercial registrado (datos/comerciales.json)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    email: Email
    nombre: TextoNoVacio
    region: TextoNoVacio


class FilaMaestro(BaseModel):
    """Una fila del maestro de contratos vigentes (un contrato). Esquema de la sección 10."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id_contrato: Annotated[str, Field(min_length=1, max_length=50)]
    cliente: TextoNoVacio
    # Texto, no número: así se conservan los ceros a la izquierda (RTN "08019995123456").
    nit_cliente: Annotated[str, Field(pattern=r"^\d+$")]  # sin puntos ni dígito de verificación
    pais: Pais
    objeto: Annotated[str, Field(min_length=1, max_length=200)]
    # Decimal y no float: un float podría convertir 120000.00 en 119999.99999.
    valor: ValorSinSeparadores  # 0 si el contrato es por demanda
    moneda: Moneda
    fecha_inicio: FechaIso
    fecha_fin: FechaIso
    requiere_poliza: Booleano
    tipo_poliza: TiposPoliza
    estado_poliza: EstadoPoliza
    comercial: str  # puede quedar vacío si el remitente no está registrado (RN10)
    ruta_sharepoint: RutaRelativa
    fecha_registro: FechaIso
    fuente: Fuente

    @model_validator(mode="after")
    def _revisar_coherencia(self) -> Self:
        """Reglas entre campos: cada una por separado puede estar bien y juntas no."""
        if self.fecha_fin < self.fecha_inicio:
            raise ValueError(
                f"fecha_fin ({self.fecha_fin}) es anterior a fecha_inicio ({self.fecha_inicio})"
            )
        if self.requiere_poliza and not self.tipo_poliza:
            raise ValueError("requiere_poliza es true pero tipo_poliza está vacío")
        if self.requiere_poliza and self.estado_poliza == "no_aplica":
            raise ValueError("requiere_poliza es true pero estado_poliza es no_aplica")
        if not self.requiere_poliza and self.tipo_poliza:
            raise ValueError("requiere_poliza es false pero tipo_poliza tiene valores")
        if not self.requiere_poliza and self.estado_poliza != "no_aplica":
            raise ValueError("requiere_poliza es false: estado_poliza debe ser no_aplica")
        return self

    def a_csv(self) -> dict[str, str]:
        """La fila como textos, en el formato exacto del CSV (lo contrario de leerla).
        Leer y volver a escribir el maestro da el mismo archivo, carácter por carácter."""
        return {
            "id_contrato": self.id_contrato,
            "cliente": self.cliente,
            "nit_cliente": self.nit_cliente,
            "pais": self.pais,
            "objeto": self.objeto,
            "valor": str(self.valor),  # Decimal conserva lo escrito: "120000.00" sigue igual
            "moneda": self.moneda,
            "fecha_inicio": self.fecha_inicio.isoformat(),
            "fecha_fin": self.fecha_fin.isoformat(),
            "requiere_poliza": "true" if self.requiere_poliza else "false",
            "tipo_poliza": ";".join(self.tipo_poliza),
            "estado_poliza": self.estado_poliza,
            "comercial": self.comercial,
            "ruta_sharepoint": self.ruta_sharepoint,
            "fecha_registro": self.fecha_registro.isoformat(),
            "fuente": self.fuente,
        }


def texto_csv(valor: object) -> str:
    """Un valor suelto en el formato del CSV del maestro: el mismo que usa a_csv().
    Lo usan las diferencias (Paso 7), las confirmaciones y el historial (Paso 8)."""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, list):
        return ";".join(str(v) for v in valor)
    return str(valor)  # textos y Decimal: str(Decimal("520000.00")) es "520000.00"


def sin_claves_vacias(datos: dict[str, object], *claves: str) -> dict[str, object]:
    """Quita esas claves si su valor es None. Sirve para agregar un campo opcional a un
    archivo que ya existe (historial, procesados) sin que todas las líneas viejas cambien:
    el campo solo aparece cuando tiene algo (Paso 22, al descartar un mensaje)."""
    return {k: v for k, v in datos.items() if not (k in claves and v is None)}


# Encabezados del CSV, en orden. Una prueba verifica que coincidan con los campos del modelo.
COLUMNAS_MAESTRO: tuple[str, ...] = (
    "id_contrato",
    "cliente",
    "nit_cliente",
    "pais",
    "objeto",
    "valor",
    "moneda",
    "fecha_inicio",
    "fecha_fin",
    "requiere_poliza",
    "tipo_poliza",
    "estado_poliza",
    "comercial",
    "ruta_sharepoint",
    "fecha_registro",
    "fuente",
)
