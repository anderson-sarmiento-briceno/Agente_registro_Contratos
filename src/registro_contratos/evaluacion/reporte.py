"""El reporte de una ronda de evaluación, en Markdown (para leer) y JSON (para comparar
rondas), en evals/reportes/ (D112).

El nombre lleva la fecha y la versión del prompt, por ejemplo
`2026-12-04-1530-prompt-v3.md`: así se ve qué cambió de una versión a la otra.
"""

import json
from dataclasses import asdict
from pathlib import Path

from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.evaluacion.escenarios import ESCENARIOS
from registro_contratos.evaluacion.ronda import ResultadoCorrida, Ronda

# Caracteres de cada respuesta del modelo en el Markdown (el JSON la guarda completa). Con
# 800 no se veía la sección de alertas de E1, que es la que más falla (primera ronda real).
MAXIMO_TEXTO = 3000


def nombre_base(ronda: Ronda) -> str:
    return f"{ronda.inicio:%Y-%m-%d-%H%M}-prompt-v{ronda.version_prompt}"


def guardar(ronda: Ronda, carpeta: Path) -> tuple[Path, Path]:
    """Escribe los dos archivos y devuelve sus rutas (Markdown, JSON)."""
    base = carpeta / nombre_base(ronda)
    markdown, datos = base.with_suffix(".md"), base.with_suffix(".json")
    escribir_texto_seguro(markdown, generar_markdown(ronda))
    escribir_texto_seguro(datos, generar_json(ronda))
    return markdown, datos


# --- JSON ----------------------------------------------------------------------------
def generar_json(ronda: Ronda) -> str:
    datos = {
        "modelo": ronda.modelo,
        "version": ronda.version,
        "inicio": ronda.inicio.isoformat(),
        "repeticiones": ronda.repeticiones,
        "tope_usd": ronda.tope_usd,
        "costo_usd": round(ronda.costo_total, 6),
        "tokens": ronda.uso_total.total,
        "aprobada": ronda.aprobada,
        "omitidas": ronda.omitidas,
        "corridas": [_corrida_json(c) for c in ronda.corridas],
    }
    return json.dumps(datos, ensure_ascii=False, indent=2) + "\n"


def _corrida_json(corrida: ResultadoCorrida) -> dict[str, object]:
    datos = asdict(corrida)
    datos["uso"] = corrida.uso.model_dump()  # Uso es de pydantic: asdict lo deja como objeto
    datos["aprobada"] = corrida.aprobada
    datos["costo"] = round(corrida.costo, 6)
    return datos


# --- Markdown ------------------------------------------------------------------------
def generar_markdown(ronda: Ronda) -> str:
    resultado = "✅ todo cumple lo obligatorio" if ronda.aprobada else "❌ hay fallas"
    lineas = [
        f"# Evaluación del agente · {ronda.inicio:%Y-%m-%d %H:%M}",
        "",
        f"- **Modelo:** {ronda.modelo}",
        f"- **Versiones:** {ronda.version}",
        f"- **Repeticiones por escenario:** {ronda.repeticiones}",
        f"- **Costo aproximado:** US${ronda.costo_total:.4f} (tope US${ronda.tope_usd:.2f}) · "
        f"{_miles(ronda.uso_total.total)} tokens",
        f"- **Resultado:** {resultado}",
    ]
    if ronda.omitidas:
        lineas.append(f"- **No se corrieron (tope de gasto):** {', '.join(ronda.omitidas)}")
    lineas += [
        "",
        "## Resumen",
        "",
        "| Escenario | Obligatorios | Deseables | Tokens | Costo |",
        "|---|---|---|---|---|",
    ]
    ids = [e for e in ESCENARIOS if ronda.de(e)]
    for escenario_id in ids:
        lineas.append(_fila_resumen(ronda, escenario_id))
    for escenario_id in ids:
        lineas += _detalle(ronda, escenario_id)
    return "\n".join(lineas) + "\n"


def _fila_resumen(ronda: Ronda, escenario_id: str) -> str:
    corridas = ronda.de(escenario_id)
    aprobadas = sum(1 for c in corridas if c.aprobada)
    deseables = [cr for c in corridas for cr in c.criterios if not cr.obligatorio]
    cumplidos = sum(1 for cr in deseables if cr.ok)
    tokens = sum(c.uso.total for c in corridas)
    costo = sum(c.costo for c in corridas)
    marca = "✅" if aprobadas == len(corridas) else "❌"
    nombre = ESCENARIOS[escenario_id].nombre
    return (
        f"| {escenario_id} · {_celda(nombre)} | {marca} {aprobadas}/{len(corridas)} | "
        f"{cumplidos}/{len(deseables)} | {tokens} | US${costo:.4f} |"
    )


def _detalle(ronda: Ronda, escenario_id: str) -> list[str]:
    corridas = ronda.de(escenario_id)
    escenario = ESCENARIOS[escenario_id]
    lineas = ["", f"## {escenario_id} · {escenario.nombre}", ""]
    lineas += ["| Criterio | Tipo | Cumplió | Detalle de las fallas |", "|---|---|---|---|"]
    for criterio in escenario.todos_los_criterios():
        resultados = [cr for c in corridas for cr in c.criterios if cr.id == criterio.id]
        cumplio = sum(1 for cr in resultados if cr.ok)
        fallas = "; ".join(
            f"#{c.repeticion}: {cr.detalle}"
            for c in corridas
            for cr in c.criterios
            if cr.id == criterio.id and not cr.ok
        )
        tipo = "obligatorio" if criterio.obligatorio else "deseable"
        lineas.append(
            f"| {_celda(criterio.descripcion)} | {tipo} | {cumplio}/{len(resultados)} | "
            f"{_celda(fallas)} |"
        )
    for corrida in corridas:
        lineas += _corrida_md(corrida)
    return lineas


def _corrida_md(corrida: ResultadoCorrida) -> list[str]:
    estado = "✅" if corrida.aprobada else "❌"
    lineas = [
        "",
        f"### Repetición {corrida.repeticion} {estado} · {corrida.uso.total} tokens · "
        f"US${corrida.costo:.4f}",
        "",
    ]
    if corrida.error:
        lineas += [f"Error inesperado: {corrida.error}", ""]
    herramientas = " → ".join(corrida.herramientas) or "ninguna"
    lineas += [f"**Herramientas, en orden:** {herramientas}", ""]
    for numero, texto in enumerate(corrida.textos, start=1):
        lineas.append(f"**Respuesta {numero}:**")
        lineas.append("")
        lineas += [f"> {linea}" if linea else ">" for linea in _recortar(texto).splitlines()]
        lineas.append("")
    return lineas


def _recortar(texto: str) -> str:
    texto = texto.strip() or "(sin texto)"
    return texto if len(texto) <= MAXIMO_TEXTO else texto[:MAXIMO_TEXTO] + " […]"


def _miles(numero: int) -> str:
    """193840 → "193.840", como se escriben los números en español."""
    return f"{numero:,}".replace(",", ".")


def _celda(texto: str) -> str:
    """Un texto dentro de una celda de tabla: sin saltos de línea ni barras."""
    return texto.replace("\n", " ").replace("|", "/")
