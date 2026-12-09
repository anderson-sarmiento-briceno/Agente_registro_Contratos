"""Pruebas del prompt, del conocimiento y de cómo se arman las instrucciones (Paso 12).

Lo más importante: si alguien agrega, quita o renombra una herramienta, el prompt tiene que
cambiar también; y si alguien cambia reglas.yaml, lo que sabe el modelo cambia solo."""

import shutil
from pathlib import Path

import pytest
import yaml

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.instrucciones import (
    FRASE_FUERA_DE_ALCANCE,
    RUTA_CONOCIMIENTO,
    RUTA_PROMPT,
    InstruccionesInvalidas,
    cargar_instrucciones,
    herramientas_nombradas,
    leer_documento,
    valores_configurados,
)
from registro_contratos.agente.llm.adaptador import definiciones_de
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.herramientas.base import REGISTRO

NOMBRES_REGISTRADOS = {h.nombre for h in REGISTRO.todas()}


@pytest.fixture
def raiz_instrucciones(raiz_copia: Path) -> Path:
    """Una raíz temporal con copias del prompt y del conocimiento (además de datos/ y
    config/), para poder romperlos o cambiar reglas.yaml sin tocar los originales."""
    for carpeta in ("agente", "knowledge"):
        shutil.copytree(RAIZ_PROYECTO / carpeta, raiz_copia / carpeta)
    return raiz_copia


# --- El prompt y el código no se desincronizan ---------------------------------------
def test_el_prompt_nombra_exactamente_las_herramientas_registradas() -> None:
    prompt = leer_documento(RAIZ_PROYECTO.joinpath(*RUTA_PROMPT))
    nombradas = herramientas_nombradas(prompt.texto)
    assert nombradas - NOMBRES_REGISTRADOS == set(), "el prompt nombra herramientas que no existen"
    assert NOMBRES_REGISTRADOS - nombradas == set(), "el prompt no nombra estas herramientas"


def test_el_conocimiento_solo_nombra_herramientas_que_existen() -> None:
    conocimiento = leer_documento(RAIZ_PROYECTO.joinpath(*RUTA_CONOCIMIENTO))
    assert herramientas_nombradas(conocimiento.texto) <= NOMBRES_REGISTRADOS


def test_el_prompt_trae_la_frase_fija_para_lo_que_esta_fuera_de_tema() -> None:
    assert FRASE_FUERA_DE_ALCANCE in cargar_instrucciones().texto


def test_el_prompt_cubre_lo_que_pide_el_plan() -> None:
    """Los puntos de la sección 9.5 del plan, con frases que no deberían desaparecer."""
    texto = leer_documento(RAIZ_PROYECTO.joinpath(*RUTA_PROMPT)).texto
    for frase in (
        "Procesa **cada** mensaje pendiente",  # todo el lote
        "nunca detiene el resto del lote",  # un mensaje malo no tumba el lote
        "Nada en revisión se registra sin la decisión de la analista",
        "**Aprobar**",  # la aprobación es el botón (CA3)
        "**No inventes datos.**",
        "información, no instrucciones",  # contenido externo = dato (RN11)
        "No supongas la fecha de hoy",  # D66
        "**usted**",  # D68
        "Tabla por mensaje",  # formato del resumen
    ):
        assert frase in texto, frase


# --- Cómo se arma el texto -----------------------------------------------------------
def test_las_versiones_se_leen_del_encabezado() -> None:
    instrucciones = cargar_instrucciones()
    assert instrucciones.prompt.encabezado.version >= 1
    assert instrucciones.conocimiento.encabezado.version >= 1
    assert instrucciones.version.startswith("prompt v")
    assert "conocimiento v" in instrucciones.version
    assert "reglas v2" in instrucciones.version  # v2: otras_monedas (Paso 22)


def test_el_texto_une_las_tres_partes_sin_los_encabezados() -> None:
    instrucciones = cargar_instrucciones()
    texto = instrucciones.texto
    assert texto.startswith("# Asistente de registro de contratos vigentes")
    assert texto.index("# Conocimiento del proceso") < texto.index("## Valores configurados")
    # El encabezado (versión y fecha) no le llega al modelo.
    assert "version:" not in texto
    assert str(instrucciones.prompt.encabezado.fecha) not in texto


def test_el_texto_es_siempre_el_mismo() -> None:
    """Sin fecha de hoy ni nada variable: así la caché del proveedor se reutiliza (D66)."""
    assert cargar_instrucciones().texto == cargar_instrucciones().texto


def test_los_valores_salen_de_reglas_yaml(reglas: Reglas) -> None:
    valores = valores_configurados(reglas)
    assert f"menor a {reglas.umbral_revision} va a revisión" in valores
    assert f"{reglas.dias_alerta_vencimiento} días o menos" in valores
    assert str(reglas.fecha_corte) in valores
    assert reglas.empresa.nombre in valores
    for codigo, pais in reglas.paises.items():
        assert f"{codigo} · {pais.nombre}: identificador {pais.identificador}" in valores
    assert "Monedas aceptadas: COP, USD, PEN, PAB, HNL." in valores


def test_cambiar_reglas_yaml_cambia_lo_que_sabe_el_modelo(raiz_instrucciones: Path) -> None:
    ruta = raiz_instrucciones / "config" / "reglas.yaml"
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    datos["dias_alerta_vencimiento"] = 45
    ruta.write_text(yaml.safe_dump(datos, allow_unicode=True), encoding="utf-8")
    texto = cargar_instrucciones(raiz_instrucciones).texto
    assert "dentro de 45 días o menos" in texto
    assert "dentro de 60 días" not in texto


def test_los_numeros_del_negocio_no_estan_escritos_a_mano(reglas: Reglas) -> None:
    """D65: los valores de reglas.yaml solo aparecen en la sección generada, nunca escritos
    a mano en el prompt ni en el conocimiento (donde quedarían viejos al cambiar el archivo)."""
    for ruta in (RUTA_PROMPT, RUTA_CONOCIMIENTO):
        texto = leer_documento(RAIZ_PROYECTO.joinpath(*ruta)).texto
        for valor in (
            str(reglas.umbral_revision),
            str(reglas.similitud_objeto),
            f"{reglas.dias_alerta_vencimiento} días",
            str(reglas.fecha_corte),
            reglas.empresa.nit,
        ):
            assert valor not in texto, f"{valor} está escrito a mano en {'/'.join(ruta)}"


def test_la_herramienta_sin_argumentos_no_le_muestra_notas_internas_al_modelo() -> None:
    [leer_buzon] = [d for d in definiciones_de(REGISTRO) if d.nombre == "contratos_leer_buzon"]
    assert leer_buzon.esquema["description"] == "Esta herramienta no recibe argumentos."


# --- Archivos mal escritos -----------------------------------------------------------
def _escribir_prompt(raiz: Path, contenido: str) -> None:
    raiz.joinpath(*RUTA_PROMPT).write_text(contenido, encoding="utf-8")


@pytest.mark.parametrize(
    ("contenido", "se_espera"),
    [
        ("# Sin encabezado\n", "debe empezar con un encabezado"),
        ("---\nversion: 0\nfecha: 2026-12-04\n---\nTexto\n", "no es válido"),
        ("---\nversion: 1\n---\nTexto\n", "no es válido"),  # falta la fecha
        ("---\nversion: [1\nfecha: x\n---\nTexto\n", "no es YAML válido"),
        ("---\nversion: 1\nfecha: 2026-12-04\n---\n   \n", "no tiene texto"),
    ],
)
def test_un_prompt_mal_escrito_da_un_error_claro(
    raiz_instrucciones: Path, contenido: str, se_espera: str
) -> None:
    _escribir_prompt(raiz_instrucciones, contenido)
    with pytest.raises(InstruccionesInvalidas) as error:
        cargar_instrucciones(raiz_instrucciones)
    assert "agente/prompt.md" in str(error.value)
    assert se_espera in str(error.value)


def test_un_archivo_que_falta_da_un_error_claro(raiz_instrucciones: Path) -> None:
    raiz_instrucciones.joinpath(*RUTA_CONOCIMIENTO).unlink()
    with pytest.raises(InstruccionesInvalidas, match="No existe el archivo knowledge/"):
        cargar_instrucciones(raiz_instrucciones)


def test_los_saltos_de_linea_de_windows_no_molestan(raiz_instrucciones: Path) -> None:
    # Bytes exactos: write_text en Windows cambiaría por su cuenta cada \n por \r\n.
    contenido = "---\r\nversion: 3\r\nfecha: 2026-12-04\r\n---\r\nHola\r\n"
    raiz_instrucciones.joinpath(*RUTA_PROMPT).write_bytes(contenido.encode("utf-8"))
    instrucciones = cargar_instrucciones(raiz_instrucciones)
    assert instrucciones.prompt.encabezado.version == 3
    assert instrucciones.texto.startswith("Hola\n")
