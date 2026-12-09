"""Fechas como las escriben los contratos, convertidas a fechas de verdad.

Formas que se reconocen (sin importar mayúsculas ni tildes):
- "quince (15) de agosto de 2026"                → 2026-08-15
- "a los doce (12) días del mes de agosto de 2026" → 2026-08-12
- "15 de agosto de 2026"                          → 2026-08-15
- "1° de septiembre de 2026" (o "1º")             → 2026-09-01
- "en el mes de agosto de 2026" (sin día)         → se reconoce el mes, no se inventa el día
- "doce (12) meses"                               → un plazo de 12 meses

Cuando hay número entre paréntesis manda el número, no la palabra: "quince (15)" se lee 15.
Una fecha que no existe ("treinta (30) de febrero") es un error claro, no se corrige.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

MESES = {
    "ENERO": 1,
    "FEBRERO": 2,
    "MARZO": 3,
    "ABRIL": 4,
    "MAYO": 5,
    "JUNIO": 6,
    "JULIO": 7,
    "AGOSTO": 8,
    "SEPTIEMBRE": 9,
    "SETIEMBRE": 9,  # así se escribe en Perú
    "OCTUBRE": 10,
    "NOVIEMBRE": 11,
    "DICIEMBRE": 12,
}

# Los patrones trabajan sobre texto normalizado (MAYÚSCULAS y sin tildes).
# "(15) DE AGOSTO DE 2026" y "(12) DIAS DEL MES DE AGOSTO DE 2026"
PATRON_DIA_ENTRE_PARENTESIS = re.compile(
    r"\((?P<dia>\d{1,2})\)\s+(?:DIAS\s+)?(?:DEL\s+MES\s+)?DE\s+(?P<mes>[A-Z]+)\s+DEL?\s+"
    r"(?:ANO\s+)?(?P<anio>\d{4})"
)
# "15 DE AGOSTO DE 2026", y también "1° DE SEPTIEMBRE DE 2026" (Paso 22, piloto msg-101).
# El ordinal se escribe con "°" (grado) o con "º" (ordinal); al normalizar, "º" se vuelve
# la letra "O" ("1º" → "1O"), por eso se aceptan los tres.
PATRON_DIA_EN_NUMERO = re.compile(
    r"(?<![\d(])(?P<dia>\d{1,2})(?:°|º|O)?\s+DE\s+(?P<mes>[A-Z]+)\s+DEL?\s+(?:ANO\s+)?"
    r"(?P<anio>\d{4})"
)
# "MES DE AGOSTO DE 2026" (sin día)
PATRON_MES_SIN_DIA = re.compile(r"\bMES\s+DE\s+(?P<mes>[A-Z]+)\s+DEL?\s+(?:ANO\s+)?(?P<anio>\d{4})")
# "(12) MESES" o "12 MESES"
PATRON_MESES = re.compile(r"(?:\((?P<entre_parentesis>\d{1,3})\)|\b(?P<suelto>\d{1,3}))\s+MESES\b")


class FechaInvalida(ValueError):
    """El texto escribe una fecha que no existe en el calendario."""


@dataclass(frozen=True)
class FechaEncontrada:
    fecha: date
    posicion: int  # dónde empieza en el texto, para saber qué va antes ("desde") y después


def fechas_en(normalizado: str) -> list[FechaEncontrada]:
    """Todas las fechas completas (con día) del texto, en el orden en que aparecen.
    Las palabras que parecen fecha pero no tienen un mes válido se ignoran."""
    encontradas = []
    for patron in (PATRON_DIA_ENTRE_PARENTESIS, PATRON_DIA_EN_NUMERO):
        for coincidencia in patron.finditer(normalizado):
            fecha = _armar_fecha(coincidencia)
            if fecha is not None:
                encontradas.append(FechaEncontrada(fecha, coincidencia.start()))
    return sorted(encontradas, key=lambda f: f.posicion)


def mes_sin_dia(normalizado: str) -> date | None:
    """Para "en el mes de agosto de 2026": devuelve el día 1 de ese mes. Quien la use
    debe marcarla con baja confianza, porque el día no está en el texto."""
    coincidencia = PATRON_MES_SIN_DIA.search(normalizado)
    if coincidencia is None or coincidencia.group("mes") not in MESES:
        return None
    return date(int(coincidencia.group("anio")), MESES[coincidencia.group("mes")], 1)


def meses_de_plazo(normalizado: str) -> int | None:
    """Los meses de un plazo: "doce (12) meses" → 12."""
    coincidencia = PATRON_MESES.search(normalizado)
    if coincidencia is None:
        return None
    return int(coincidencia.group("entre_parentesis") or coincidencia.group("suelto"))


def fin_por_meses(inicio: date, meses: int) -> date:
    """El último día de un plazo de N meses: 2026-08-15 + 12 meses → 2027-08-14.
    Se va al mismo día N meses después y se resta un día (el plazo incluye el día de
    inicio). Si ese día no existe en el mes de llegada (31 de enero + 1 mes → "31 de
    febrero"), el plazo termina el último día de ese mes (28 o 29 de febrero)."""
    total = inicio.month - 1 + meses
    anio, mes = inicio.year + total // 12, total % 12 + 1
    ultimo_dia = _dias_del_mes(anio, mes)
    if inicio.day > ultimo_dia:
        return date(anio, mes, ultimo_dia)
    return date(anio, mes, inicio.day) - timedelta(days=1)


def _dias_del_mes(anio: int, mes: int) -> int:
    siguiente = date(anio + mes // 12, mes % 12 + 1, 1)
    return (siguiente - timedelta(days=1)).day


def _armar_fecha(coincidencia: re.Match[str]) -> date | None:
    mes = MESES.get(coincidencia.group("mes"))
    if mes is None:
        return None  # "15 DE TODOS DE 2026" no es una fecha
    dia, anio = int(coincidencia.group("dia")), int(coincidencia.group("anio"))
    try:
        return date(anio, mes, dia)
    except ValueError as error:
        raise FechaInvalida(
            f"la fecha «{dia} de {coincidencia.group('mes').lower()} de {anio}» no existe"
        ) from error
