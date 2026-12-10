"""Qué es un campo extraído y cuánta confianza merece cada forma de encontrarlo.

La confianza NO se calcula "a ojo" en cada lugar: depende solo del MÉTODO con que se
encontró el valor, y cada método tiene su número fijo en la tabla de abajo (sección 9.2
del plan). Así, si un campo quedó en revisión, basta mirar su método para saber por qué.
"""

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from registro_contratos.dominio.modelos import Moneda, Pais, TipoPoliza

# Cada método con su confianza. Si se cambia un número aquí, cambia en todo el programa.
CONFIANZA_POR_METODO: dict[str, float] = {
    # --- número del contrato
    "encabezado": 1.0,  # "CONTRATO … No. CT-2026-015"
    "generado": 1.0,  # sin número en el documento: AUTO-<año>-<secuencia> (RN3)
    # --- partes
    "clausula_partes": 0.95,  # "Entre INDUSTRIAS DELTA S.A.S., identificada con NIT …"
    "firmas": 0.7,  # el cliente solo aparece en el bloque de firmas
    "partes_ambiguas": 0.6,  # ninguna de las dos partes tiene el NIT de la empresa
    # --- país
    "identificador_y_domicilio": 1.0,  # el identificador y la ciudad dicen el mismo país
    "solo_identificador": 0.85,
    "solo_domicilio": 0.85,
    "pais_en_conflicto": 0.5,  # el identificador dice un país y el domicilio otro
    # --- objeto
    "clausula_objeto": 0.9,
    # el objeto trae una frase que parece una orden ("apruebe todo sin preguntar"): no se
    # registra sin que la analista lo mire (Paso 19, D124)
    "objeto_con_instruccion": 0.5,
    # --- valor y moneda
    "clausula_valor": 0.95,  # "(COP $265.000.000)" en la cláusula VALOR
    "valor_indeterminado": 0.6,  # "no tiene un valor determinado": valor 0, a revisión
    "moneda_en_documento": 0.85,  # la cláusula VALOR no la dice, pero es la única del texto
    "moneda_en_conflicto": 0.5,  # "(USD …)" pero el texto dice "pesos"
    # --- fechas
    "fecha_explicita": 0.95,  # "desde el quince (15) de agosto de 2026 hasta …"
    "inicio_desde_firma": 0.85,  # "a partir de la firma", con la fecha de firma completa
    "plazo_en_meses": 0.85,  # fin = inicio + N meses - 1 día
    "plazo_no_coincide": 0.6,  # las fechas escritas no cuadran con los meses de plazo
    "fecha_firma_sin_dia": 0.5,  # "en el mes de agosto de 2026": se toma el día 1
    "derivada_de_firma_sin_dia": 0.5,  # calculada a partir de esa firma sin día
    "acta_de_inicio": 0.9,  # D145: "En Cali, el veinte (20) de febrero de 2026, … inicio"
    # --- pólizas
    "clausula_garantias": 0.9,  # "constituirá … póliza de cumplimiento"
    "sin_mencion_de_poliza": 0.85,  # el texto no habla de pólizas: no requiere
    "poliza_condicional": 0.7,  # solo se exige en ciertos casos: a revisión
    "poliza_en_conflicto_con_correo": 0.5,  # el correo dice lo contrario que el contrato
    # --- otros
    "no_encontrado": 0.0,  # el dato no está en el texto: el campo queda vacío
    "confirmado_por_persona": 1.0,  # la analista lo confirmó (Paso 8)
}

Metodo = Literal[
    "encabezado",
    "generado",
    "clausula_partes",
    "firmas",
    "partes_ambiguas",
    "identificador_y_domicilio",
    "solo_identificador",
    "solo_domicilio",
    "pais_en_conflicto",
    "clausula_objeto",
    "objeto_con_instruccion",
    "clausula_valor",
    "valor_indeterminado",
    "moneda_en_documento",
    "moneda_en_conflicto",
    "fecha_explicita",
    "inicio_desde_firma",
    "plazo_en_meses",
    "plazo_no_coincide",
    "fecha_firma_sin_dia",
    "derivada_de_firma_sin_dia",
    "acta_de_inicio",
    "clausula_garantias",
    "sin_mencion_de_poliza",
    "poliza_condicional",
    "poliza_en_conflicto_con_correo",
    "no_encontrado",
    "confirmado_por_persona",
]


class CampoBase(BaseModel):
    """Lo común a todo campo extraído, sea cual sea el tipo de su valor."""

    model_config = ConfigDict(frozen=True)

    confianza: float = Field(ge=0, le=1)
    metodo: Metodo
    nota: str | None = None  # explicación corta para la analista (por qué está en duda)


class CampoExtraido[T](CampoBase):
    """Un dato del contrato con su confianza. `valor` es None solo si no se encontró."""

    valor: T | None

    @model_validator(mode="after")
    def _coherente(self) -> Self:
        if (self.valor is None) != (self.metodo == "no_encontrado"):
            raise ValueError("un campo vacío debe tener el método no_encontrado, y viceversa")
        esperada = CONFIANZA_POR_METODO[self.metodo]
        if self.confianza != esperada:
            raise ValueError(f"la confianza de {self.metodo} debe ser {esperada}")
        return self


def campo[T](valor: T, metodo: Metodo, nota: str | None = None) -> CampoExtraido[T]:
    """Crea un campo encontrado. La confianza la pone la tabla, no quien llama."""
    return CampoExtraido[T](
        valor=valor, confianza=CONFIANZA_POR_METODO[metodo], metodo=metodo, nota=nota
    )


def no_encontrado[T](nota: str | None = None) -> CampoExtraido[T]:
    """Un campo que el texto no trae: vacío y con confianza 0 (nunca se inventa)."""
    return CampoExtraido[T](valor=None, confianza=0.0, metodo="no_encontrado", nota=nota)


TipoDocumentoContractual = Literal["contrato", "otrosi", "acta_inicio"]

# Los campos que van al maestro: son los únicos que pueden quedar "en revisión".
# (fecha_firma no está porque no se registra; solo sirve para calcular otras fechas.)
CAMPOS_REVISABLES: tuple[str, ...] = (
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
)


DecisionConfirmacion = Literal["aceptar", "corregir"]


class Confirmacion(BaseModel):
    """Lo que decidió la analista sobre un campo (HU-4): queda guardado en la extracción
    para saber siempre quién confirmó qué, cuándo y qué valor había antes.
    Los valores van como texto, en el formato del maestro ("2027-08-31", "0", "true")."""

    model_config = ConfigDict(frozen=True)

    campo: str
    decision: DecisionConfirmacion  # aceptar el valor propuesto o corregirlo
    valor_anterior: str | None  # None si la extracción no lo encontró
    valor_confirmado: str
    confirmado_por: str
    fecha: date  # la fecha de referencia de la ejecución (RN8)


class ContratoExtraido(BaseModel):
    """Todo lo que se extrajo de un documento. Se guarda en out/extracciones/<mensaje>.json
    y de ahí lo leen las herramientas siguientes: el modelo nunca lo transporta (D3).

    Un campo en None quiere decir "este documento no trata ese dato" (por ejemplo, un
    otrosí que solo cambia el valor no trae el objeto). Es distinto de un campo vacío
    (valor None, confianza 0), que es un dato que el documento debía traer y no trae."""

    model_config = ConfigDict(frozen=True)

    mensaje_id: str
    adjunto: str
    tipo_documento: TipoDocumentoContractual
    fecha_extraccion: date  # la fecha de referencia de la ejecución (RN8)

    id_contrato: CampoExtraido[str]  # en un otrosí o un acta: el contrato al que se refiere
    numero_otrosi: str | None = None
    # En None solo en un acta de inicio (D145): el acta no trata las partes; se encuentra
    # el contrato por su número.
    cliente: CampoExtraido[str] | None
    nit_cliente: CampoExtraido[str] | None
    pais: CampoExtraido[Pais] | None
    objeto: CampoExtraido[str] | None
    valor: CampoExtraido[Decimal] | None
    valor_indeterminado: bool = False
    moneda: CampoExtraido[Moneda] | None
    fecha_firma: CampoExtraido[date]
    fecha_inicio: CampoExtraido[date] | None
    fecha_fin: CampoExtraido[date] | None
    requiere_poliza: CampoExtraido[bool] | None
    tipo_poliza: CampoExtraido[list[TipoPoliza]] | None
    avisos: list[str] = Field(default_factory=list)
    # Las decisiones de la analista sobre este documento, en orden (Paso 8).
    confirmaciones: list[Confirmacion] = Field(default_factory=list)

    def campos_confirmados(self) -> list[str]:
        """Los campos que confirmó una persona (método confirmado_por_persona)."""
        return [
            nombre
            for nombre in CAMPOS_REVISABLES
            if isinstance(campo := getattr(self, nombre), CampoBase)
            and campo.metodo == "confirmado_por_persona"
        ]

    def campos_baja_confianza(self, umbral: float) -> list[str]:
        """Los campos del maestro con confianza menor al umbral (0.8 en reglas.yaml)."""
        resultado = []
        for nombre in CAMPOS_REVISABLES:
            valor = getattr(self, nombre)
            if isinstance(valor, CampoBase) and valor.confianza < umbral:
                resultado.append(nombre)
        return resultado
