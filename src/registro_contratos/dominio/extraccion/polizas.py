"""¿El contrato exige póliza? ¿De qué tipo? ¿Con alguna condición?

Se leen los párrafos que hablan de "póliza" (normalmente la cláusula de GARANTÍAS):
- si no hay ninguno, el contrato no exige póliza (confianza 0.85);
- si hay, exige póliza y se buscan los tipos con las palabras de reglas.yaml (0.9);
- si la exigencia tiene una condición ("para cada orden de servicio cuyo valor supere…"),
  queda en revisión (0.7): la analista decide (pregunta abierta 18.3 del plan).

El correo NO cambia el resultado, solo lo pone en duda: si dice "no pide póliza" y el
contrato tiene garantías (o al revés), el campo baja a 0.5 y va a revisión (sección 9.2).
"""

import re
from dataclasses import dataclass

from registro_contratos.dominio.extraccion.confianza import CampoExtraido, campo, no_encontrado
from registro_contratos.dominio.modelos import TipoPoliza
from registro_contratos.dominio.reglas import Reglas, tipos_poliza_en_texto
from registro_contratos.dominio.texto import normalizar

PATRON_POLIZA = re.compile(r"\bPOLIZAS?\b")
# Frases que ponen una condición a la póliza (sobre texto normalizado).
PATRON_CONDICION = re.compile(
    r"CUYO VALOR SUPERE|QUE SUPERE|SOLO PARA|UNICAMENTE PARA|SIEMPRE QUE|EN CASO DE QUE"
    r"|CUANDO EL VALOR"
)
# Lo que puede decir el correo (sobre texto normalizado).
PATRON_CORREO_SIN_POLIZA = re.compile(
    r"\bNO\s+(?:PIDE|REQUIERE|LLEVA|TIENE|EXIGE|NECESITA)\s+POLIZA|\bSIN\s+POLIZA"
)
PATRON_CORREO_CON_POLIZA = re.compile(r"\b(?:PIDE|REQUIERE|LLEVA|EXIGE|NECESITA)\s+POLIZA")

NOTA_CONDICIONAL = "la cláusula de garantías pone una condición para exigir la póliza"


@dataclass(frozen=True)
class Polizas:
    requiere_poliza: CampoExtraido[bool]
    tipo_poliza: CampoExtraido[list[TipoPoliza]]


def leer_polizas(texto: str, reglas: Reglas, cuerpo_correo: str) -> Polizas:
    """Lee la exigencia de póliza del contrato y la contrasta con lo que dice el correo."""
    parrafos = [normalizar(p) for p in texto.splitlines() if PATRON_POLIZA.search(normalizar(p))]
    correo = _lo_que_dice_el_correo(cuerpo_correo)

    if not parrafos:
        if correo == "con_poliza":
            nota = "el correo dice que requiere póliza, pero el contrato no habla de pólizas"
            return Polizas(
                campo(False, "poliza_en_conflicto_con_correo", nota),
                campo([], "poliza_en_conflicto_con_correo", nota),
            )
        return Polizas(campo(False, "sin_mencion_de_poliza"), campo([], "sin_mencion_de_poliza"))

    tipos = tipos_poliza_en_texto(reglas, " ".join(parrafos))
    tipo_campo: CampoExtraido[list[TipoPoliza]] = (
        campo(tipos, "clausula_garantias")
        if tipos
        else no_encontrado("el contrato exige póliza pero no dice de qué tipo")
    )
    if correo == "sin_poliza":
        nota = "el correo dice que no pide póliza, pero el contrato tiene cláusula de garantías"
        return Polizas(campo(True, "poliza_en_conflicto_con_correo", nota), tipo_campo)
    if any(PATRON_CONDICION.search(p) for p in parrafos):
        return Polizas(campo(True, "poliza_condicional", NOTA_CONDICIONAL), tipo_campo)
    return Polizas(campo(True, "clausula_garantias"), tipo_campo)


def _lo_que_dice_el_correo(cuerpo: str) -> str | None:
    """"sin_poliza", "con_poliza" o None si el correo no habla de pólizas.
    Primero se busca la negación: "no pide póliza" también contiene "pide póliza"."""
    normalizado = normalizar(cuerpo)
    if PATRON_CORREO_SIN_POLIZA.search(normalizado):
        return "sin_poliza"
    if PATRON_CORREO_CON_POLIZA.search(normalizado):
        return "con_poliza"
    return None
