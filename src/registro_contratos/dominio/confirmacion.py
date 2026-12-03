"""La analista confirma o corrige un campo dudoso (HU-4).

Qué pasa al confirmar un campo:
  1. Si CORRIGE, el valor que escribió se revisa igual que uno sacado del contrato:
     fecha AAAA-MM-DD, número sin separadores, moneda y país conocidos, etc.
     Si ACEPTA, se toma el valor que ya propuso la extracción (tiene que haber uno).
  2. El campo queda con confianza 1.0 y el método "confirmado_por_persona".
  3. Se anota la decisión (Confirmacion): el valor anterior, quién y cuándo.

Este módulo no lee ni escribe archivos: recibe la extracción y devuelve la nueva.
Quién lo pide (la herramienta contratos_confirmar_campo) es la que la guarda, y esa
herramienta solo la ejecuta el servidor cuando la persona pulsa Aprobar (Paso 14).
"""

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field, TypeAdapter, ValidationError

from registro_contratos.dominio.extraccion.confianza import (
    CAMPOS_REVISABLES,
    CampoExtraido,
    Confirmacion,
    ContratoExtraido,
    DecisionConfirmacion,
    campo,
)
from registro_contratos.dominio.modelos import (
    Booleano,
    FechaIso,
    TiposPoliza,
    ValorSinSeparadores,
    texto_csv,
)
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.dominio.validacion import describir_error_validacion


class ConfirmacionInvalida(ValueError):
    """La confirmación no se puede aplicar. El mensaje es para la analista."""


# --- Revisar el valor que escribió la analista --------------------------------------
# Cada campo con su forma válida. Son los MISMOS tipos del maestro (modelos.py): así un
# valor corregido nunca entra con un formato que el maestro rechazaría después.
_Texto = Annotated[str, Field(min_length=1)]
_ADAPTADORES: dict[str, TypeAdapter[object]] = {
    # Letras mayúsculas, números y guiones: CT-2026-015, CM-2026-03, AUTO-2026-001.
    "id_contrato": TypeAdapter(
        Annotated[str, Field(pattern=r"^[A-Z0-9]+(-[A-Z0-9]+)*$", max_length=50)]
    ),
    "cliente": TypeAdapter(_Texto),
    "nit_cliente": TypeAdapter(Annotated[str, Field(pattern=r"^\d+$")]),
    "objeto": TypeAdapter(_Texto),
    "valor": TypeAdapter(ValorSinSeparadores),
    "fecha_inicio": TypeAdapter(FechaIso),
    "fecha_fin": TypeAdapter(FechaIso),
    "requiere_poliza": TypeAdapter(Booleano),
    "tipo_poliza": TypeAdapter(TiposPoliza),
}


def interpretar_valor(nombre: str, texto: str, reglas: Reglas) -> object:
    """Convierte el texto de la analista al tipo del campo, o explica qué está mal.
    País y moneda se revisan contra reglas.yaml (las listas que usa la extracción)."""
    texto = texto.strip()
    if nombre == "pais":
        return _uno_de(nombre, texto.upper(), list(reglas.paises))
    if nombre == "moneda":
        return _uno_de(nombre, texto.upper(), list(reglas.monedas))
    adaptador = _ADAPTADORES.get(nombre)
    if adaptador is None:
        raise ConfirmacionInvalida(f"el campo {nombre} no se puede confirmar")
    try:
        return adaptador.validate_python(texto)
    except ValidationError as error:
        raise ConfirmacionInvalida(
            f"{nombre}: " + "; ".join(describir_error_validacion(error))
        ) from error


def _uno_de(nombre: str, texto: str, permitidos: list[str]) -> str:
    """El texto, si es uno de los permitidos ("co" vale como "CO")."""
    if texto not in permitidos:
        raise ConfirmacionInvalida(
            f"{nombre}: «{texto}» no es un valor permitido (se espera {', '.join(permitidos)})"
        )
    return texto


# --- Aplicar la confirmación --------------------------------------------------------
def confirmar(
    contrato: ContratoExtraido,
    *,
    nombre: str,
    decision: DecisionConfirmacion,
    valor: str | None,
    confirmado_por: str,
    hoy: date,
    reglas: Reglas,
) -> ContratoExtraido:
    """Devuelve la extracción con el campo confirmado y la decisión anotada."""
    if nombre not in CAMPOS_REVISABLES:
        raise ConfirmacionInvalida(
            f"el campo {nombre} no se puede confirmar (se espera uno de: "
            f"{', '.join(CAMPOS_REVISABLES)})"
        )
    actual = getattr(contrato, nombre)
    if not isinstance(actual, CampoExtraido):
        # Un otrosí no trata todos los campos (por ejemplo, el objeto): no hay qué confirmar.
        raise ConfirmacionInvalida(
            f"el {contrato.tipo_documento} de {contrato.mensaje_id} no trata el campo {nombre}"
        )

    nuevo_valor = _valor_decidido(nombre, actual, decision, valor, reglas)
    _revisar_fechas(contrato, nombre, nuevo_valor)

    confirmacion = Confirmacion(
        campo=nombre,
        decision=decision,
        valor_anterior=None if actual.valor is None else texto_csv(actual.valor),
        valor_confirmado=texto_csv(nuevo_valor),
        confirmado_por=confirmado_por,
        fecha=hoy,
    )
    nota = f"confirmado por {confirmado_por} el {hoy.isoformat()}"
    cambios: dict[str, object] = {
        nombre: campo(nuevo_valor, "confirmado_por_persona", nota).model_dump(),
        "confirmaciones": [*contrato.confirmaciones, confirmacion],
    }
    if nombre == "valor" and isinstance(nuevo_valor, Decimal):
        # Si la analista da un valor, ya no es "por demanda": solo si confirma el 0 lo sigue siendo.
        cambios["valor_indeterminado"] = contrato.valor_indeterminado and nuevo_valor == 0
    # model_validate (y no model_copy) para que Pydantic revise el campo con su tipo real.
    return ContratoExtraido.model_validate({**contrato.model_dump(), **cambios})


def _valor_decidido(
    nombre: str,
    actual: CampoExtraido[object],
    decision: DecisionConfirmacion,
    valor: str | None,
    reglas: Reglas,
) -> object:
    """El valor que queda: el propuesto (aceptar) o el que escribió la analista (corregir)."""
    if decision == "aceptar":
        if valor is not None:
            raise ConfirmacionInvalida("para aceptar no se envía un valor; para cambiarlo, corrija")
        if actual.valor is None:
            raise ConfirmacionInvalida(
                f"el campo {nombre} no tiene un valor propuesto que aceptar: corríjalo con el "
                "valor correcto"
            )
        return actual.valor
    # Vacío solo vale para tipo_poliza: es la forma de decir "no requiere ninguna póliza".
    if valor is None or (not valor.strip() and nombre != "tipo_poliza"):
        raise ConfirmacionInvalida("para corregir hay que dar el valor correcto")
    return interpretar_valor(nombre, valor, reglas)


def _revisar_fechas(contrato: ContratoExtraido, nombre: str, nuevo_valor: object) -> None:
    """Que la fecha confirmada no deje el fin antes del inicio."""
    if nombre not in ("fecha_inicio", "fecha_fin") or not isinstance(nuevo_valor, date):
        return
    inicio = nuevo_valor if nombre == "fecha_inicio" else _fecha(contrato.fecha_inicio)
    fin = nuevo_valor if nombre == "fecha_fin" else _fecha(contrato.fecha_fin)
    if inicio is not None and fin is not None and fin < inicio:
        raise ConfirmacionInvalida(
            f"con ese valor la fecha de fin ({fin.isoformat()}) quedaría antes del inicio "
            f"({inicio.isoformat()})"
        )


def _fecha(campo_fecha: CampoExtraido[date] | None) -> date | None:
    return campo_fecha.valor if campo_fecha is not None else None


# --- Volver a extraer sin perder lo confirmado (decisión del Paso 8) ----------------
def conservar_confirmados(
    nuevo: ContratoExtraido, anterior: ContratoExtraido | None
) -> ContratoExtraido:
    """Si se vuelve a extraer un mensaje, lo que ya confirmó la analista se conserva: una
    extracción nueva no debe borrar su trabajo en silencio. Se avisa qué se conservó."""
    if anterior is None:
        return nuevo
    conservados = [
        nombre
        for nombre in anterior.campos_confirmados()
        if getattr(nuevo, nombre) is not None  # el documento sigue tratando ese campo
    ]
    if not conservados:
        return nuevo
    datos = nuevo.model_dump()
    anteriores = anterior.model_dump()
    for nombre in conservados:
        datos[nombre] = anteriores[nombre]
    if "valor" in conservados:
        datos["valor_indeterminado"] = anterior.valor_indeterminado
    datos["confirmaciones"] = anteriores["confirmaciones"]
    datos["avisos"] = [
        *nuevo.avisos,
        "se conservaron los campos que ya había confirmado la analista: " + ", ".join(conservados),
    ]
    return ContratoExtraido.model_validate(datos)
