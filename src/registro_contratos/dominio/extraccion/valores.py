"""Cifras y monedas de la cláusula VALOR.

Cada contrato escribe los números a su manera, y hay que respetarla:
- "265.000.000"  (punto de miles, Colombia)  → 265000000
- "120,000.00"   (coma de miles, punto decimal) → 120000 (decimales en cero: se quitan)
- "1.250,50"     (punto de miles, coma decimal) → 1250.50
Regla: si hay punto y coma, el ÚLTIMO de los dos es el separador decimal. Si hay solo uno
y lo siguen grupos de exactamente 3 dígitos, es separador de miles.
"""

import re
from decimal import Decimal, InvalidOperation

from registro_contratos.dominio.modelos import Moneda
from registro_contratos.dominio.reglas import Reglas

# La cifra entre paréntesis que acompaña el valor en letras:
# "(COP $265.000.000)", "(USD 120,000.00)", "($210.000.000)". Sobre texto normalizado.
PATRON_CIFRA = re.compile(
    r"\(\s*(?P<codigo>[A-Z]{3})?\s*(?:US)?\$?\s*(?P<numero>\d(?:[\d.,]*\d)?)\s*\)"
)
# Frases de un contrato sin valor fijo ("por demanda", contrato marco).
PATRON_INDETERMINADO = re.compile(
    r"NO TIENE (?:UN )?VALOR DETERMINADO|SIN VALOR DETERMINADO|VALOR INDETERMINADO"
    r"|CUANTIA INDETERMINADA|POR DEMANDA"
)


class CifraInvalida(ValueError):
    """Una cifra con separadores que no siguen ninguna de las formas conocidas."""


class MonedaDesconocida(ValueError):
    """El contrato usa una moneda que no está en reglas.yaml."""


def leer_cifra(texto: str) -> Decimal:
    """Convierte "265.000.000", "120,000.00" o "1.250,50" en un número exacto."""
    if "." in texto and "," in texto:
        decimal_sep = "." if texto.rfind(".") > texto.rfind(",") else ","
        miles_sep = "," if decimal_sep == "." else "."
        entero, _, decimales = texto.rpartition(decimal_sep)
        _exigir_grupos_de_tres(entero, miles_sep, texto)
        limpio = entero.replace(miles_sep, "") + "." + decimales
    elif "." in texto or "," in texto:
        separador = "." if "." in texto else ","
        partes = texto.split(separador)
        if len(partes) > 2 or len(partes[-1]) == 3:  # "265.000.000" o "120,000": miles
            _exigir_grupos_de_tres(texto, separador, texto)
            limpio = texto.replace(separador, "")
        else:  # "120000.5" o "120000,50": decimal
            limpio = texto.replace(separador, ".")
    else:
        limpio = texto
    try:
        numero = Decimal(limpio)
    except InvalidOperation as error:
        raise CifraInvalida(f"la cifra «{texto}» no es un número válido") from error
    # D141: sin decimales cuando son cero ("190,000.00" → 190000), igual que el resto del
    # maestro. Si hay centavos de verdad ("1.250,50"), se conservan.
    return numero.quantize(Decimal(1)) if numero == numero.to_integral_value() else numero


def _exigir_grupos_de_tres(entero: str, separador: str, original: str) -> None:
    """En "265.000.000" cada grupo después del primero tiene 3 dígitos. "26.50.000" no."""
    grupos = entero.split(separador)
    if not grupos[0] or len(grupos[0]) > 3 or any(len(g) != 3 for g in grupos[1:]):
        raise CifraInvalida(f"la cifra «{original}» tiene los separadores de miles mal puestos")


def cifra_y_codigo(normalizado: str, reglas: Reglas) -> tuple[Decimal, Moneda | None] | None:
    """La primera cifra entre paréntesis del párrafo y su código de moneda, si lo tiene.
    Un código que no está en reglas.yaml (por ejemplo EUR) es un error claro."""
    coincidencia = PATRON_CIFRA.search(normalizado)
    if coincidencia is None:
        return None
    codigo = coincidencia.group("codigo")
    moneda: Moneda | None = None
    if codigo is not None:
        moneda = next((m for m in reglas.monedas if m == codigo), None)
        if moneda is None:
            permitidas = ", ".join(reglas.monedas)
            raise MonedaDesconocida(
                f"la moneda «{codigo}» no es una de las permitidas ({permitidas})"
            )
    return leer_cifra(coincidencia.group("numero")), moneda


def es_valor_indeterminado(normalizado: str) -> bool:
    """¿El párrafo dice que el contrato no tiene un valor fijo?"""
    return PATRON_INDETERMINADO.search(normalizado) is not None
