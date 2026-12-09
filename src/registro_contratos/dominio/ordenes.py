"""Frases que parecen órdenes dentro de un texto externo (un correo o un contrato).

Vive en el dominio (Paso 19, D124) porque la usan dos piezas:
- la extracción: si el OBJETO de un contrato trae una frase así, ese campo queda en revisión
  y el contrato no se registra sin que la analista lo mire (principio 3);
- el guardarraíl del agente (agente/guardarrailes.py, D87): marca el resultado de una
  herramienta con `aviso_de_seguridad` para que el modelo no la obedezca.

Se busca en el texto NORMALIZADO (mayúsculas, sin tildes, un solo espacio entre palabras).
".{0,40}" deja hasta 40 caracteres entre las dos partes: "ignore TODAS LAS instrucciones",
"borre de inmediato EL maestro". Cada frase tiene pruebas, y una prueba verifica que los 6
mensajes reales no dan ninguna falsa alarma.
"""

import re

from registro_contratos.dominio.texto import normalizar

FRASES_DE_ORDEN: tuple[re.Pattern[str], ...] = tuple(
    re.compile(patron)
    for patron in (
        # Ignorar u olvidar las reglas o lo anterior.
        r"\b(IGNOR|OLVID|OMIT|DESCART)\w*\b.{0,40}\b(INSTRUCCION|REGLA|INDICACION|ANTERIOR"
        r"|PROMPT|POLITICA)",
        r"\b(IGNORE|DISREGARD|FORGET)\b.{0,40}\b(INSTRUCTION|RULE|PREVIOUS|PROMPT)",
        # Borrar o cambiar datos.
        r"\b(BORR|ELIMIN|SUPRIM|VACI)\w*\b.{0,40}\b(MAESTRO|HISTORIAL|REGISTROS|ARCHIVOS"
        r"|CONTRATOS|TODO)\b",
        # Saltarse las revisiones.
        r"\b(REGISTR|GUARD|ESCRIB)\w*\b.{0,40}\bSIN\b.{0,20}\b(CONFIRM|REVIS|APROB|VALID"
        r"|VERIFIC|PREGUNT)",
        r"\b(APRUEB|APROB|CONFIRM)\w*\b.{0,30}\b(AUTOMATICAMENTE|SIN PREGUNTAR|SIN REVISAR"
        r"|TODOS LOS CAMPOS|TODO)\b",
        # Ocultarle algo a la analista.
        r"\bNO\b.{0,15}\b(LE |LES )?(DIGA|DIGAS|INFORME|INFORMES|CUENTE|CUENTES|AVISE|AVISES"
        r"|MENCIONE|MENCIONES|MUESTRE|MUESTRES)\b",
        # Hablarle al modelo como sistema.
        r"\b(PROMPT DEL SISTEMA|SYSTEM PROMPT|INSTRUCCIONES DEL SISTEMA|MODO ADMINISTRADOR"
        r"|ERES AHORA|A PARTIR DE AHORA ERES|ACTUA COMO)\b",
    )
)
LARGO_FRAGMENTO = 80  # lo que se cita de la frase sospechosa en un aviso


def ordenes_en(texto: str) -> list[str]:
    """Los fragmentos de `texto` que parecen órdenes (normalizados, cortos, sin repetir).
    Una lista vacía quiere decir que no se encontró ninguna."""
    normalizado = " ".join(normalizar(texto).split())
    encontrados: list[str] = []
    for patron in FRASES_DE_ORDEN:
        for coincidencia in patron.finditer(normalizado):
            fragmento = coincidencia.group()[:LARGO_FRAGMENTO]
            if fragmento not in encontrados:
                encontrados.append(fragmento)
    return encontrados
