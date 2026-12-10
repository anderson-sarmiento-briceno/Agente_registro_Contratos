"""Pruebas de modulo/ y de scripts/servidor_mcp.py (Paso 21, D135 y D137).

La más importante: modulo/ tiene que coincidir con sus fuentes (el prompt, el conocimiento,
las reglas y el registro de herramientas). Si alguien cambia una y no vuelve a exportar,
esta prueba falla, y con ella el CI.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from registro_contratos.agente.instrucciones import cargar_instrucciones, valores_configurados
from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.reglas import cargar_reglas, ruta_reglas
from registro_contratos.herramientas.base import REGISTRO
from registro_contratos.reutilizable.modulo import (
    ARCHIVO_AGENTE,
    ARCHIVO_LEEME,
    ARCHIVO_SKILL,
    archivos_del_modulo,
    desactualizados,
    escribir_modulo,
)


def _encabezado(texto: str) -> dict[str, str]:
    """El encabezado YAML entre las dos primeras líneas '---'."""
    assert texto.startswith("---\n")
    datos = yaml.safe_load(texto.split("---\n")[1])
    assert isinstance(datos, dict)
    return datos


def test_modulo_esta_al_dia_con_sus_fuentes() -> None:
    viejos = desactualizados(RAIZ_PROYECTO, archivos_del_modulo(RAIZ_PROYECTO))
    assert viejos == [], (
        f"modulo/ no está al día ({', '.join(viejos)}). "
        "Corra: uv run python scripts/exportar_modulo.py"
    )


def test_agente_lleva_el_prompt_y_las_herramientas_del_registro() -> None:
    texto = archivos_del_modulo(RAIZ_PROYECTO)[ARCHIVO_AGENTE]
    encabezado = _encabezado(texto)
    assert encabezado["name"] == "registro-contratos"
    herramientas = [h.strip() for h in encabezado["tools"].split(",")]
    assert herramientas == [f"mcp__registro-contratos__{h.nombre}" for h in REGISTRO.todas()]
    assert cargar_instrucciones().prompt.texto in texto


def test_skill_lleva_el_conocimiento_y_los_valores_de_las_reglas() -> None:
    texto = archivos_del_modulo(RAIZ_PROYECTO)[ARCHIVO_SKILL]
    assert _encabezado(texto)["name"] == "registro-contratos"
    assert cargar_instrucciones().conocimiento.texto in texto
    assert valores_configurados(cargar_reglas(ruta_reglas(RAIZ_PROYECTO))) in texto


def test_un_cambio_en_las_reglas_desactualiza_el_modulo(raiz_copia: Path) -> None:
    # Una copia del proyecto con modulo/ exportado y luego otro umbral en reglas.yaml.
    for carpeta in ("agente", "knowledge"):
        (raiz_copia / carpeta).mkdir()
        for archivo in (RAIZ_PROYECTO / carpeta).glob("*.md"):
            (raiz_copia / carpeta / archivo.name).write_bytes(archivo.read_bytes())
    escribir_modulo(raiz_copia, archivos_del_modulo(raiz_copia))
    assert desactualizados(raiz_copia, archivos_del_modulo(raiz_copia)) == []

    reglas = raiz_copia / "config" / "reglas.yaml"
    texto = reglas.read_text(encoding="utf-8")
    assert "dias_alerta_vencimiento: 60" in texto
    nuevo = texto.replace("dias_alerta_vencimiento: 60", "dias_alerta_vencimiento: 45")
    reglas.write_text(nuevo, encoding="utf-8")
    assert desactualizados(raiz_copia, archivos_del_modulo(raiz_copia)) == [ARCHIVO_SKILL]


def test_la_guia_dice_que_hay_en_linea() -> None:
    texto = archivos_del_modulo(RAIZ_PROYECTO)[ARCHIVO_LEEME]
    assert "| `contratos_leer_buzon` | sí |" in texto
    assert "| `contratos_extraer` | sí |" in texto
    assert "| `contratos_registrar` | no (página o equipo) |" in texto
    # La guía de un minuto: la URL lista para pegar en «Agregar conector personalizado».
    assert "https://registro-contratos-onss.onrender.com/mcp" in texto
    assert "Agregar conector personalizado" in texto
    # Claude propone OAuth por defecto: la guía dice que se elija «sin autenticación».
    assert "sin autenticación" in texto
    # Piloto (Paso 22): un proyecto de Claude con otros conectores mezclaba las herramientas.
    assert "fuera de otros proyectos" in texto
    assert "menos de 5 herramientas" in texto
    assert "{{" not in texto  # la plantilla no dejó nada sin llenar


# --- scripts/servidor_mcp.py ---------------------------------------------------------------
@pytest.fixture(scope="module")
def servidor() -> ModuleType:
    """scripts/ no es un paquete, así que el script se carga desde su ruta."""
    ruta = RAIZ_PROYECTO / "scripts" / "servidor_mcp.py"
    spec = importlib.util.spec_from_file_location("servidor_mcp_script", ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_por_defecto_trabaja_en_out_mcp(servidor: ModuleType, tmp_path: Path) -> None:
    contexto = servidor.armar_contexto(["--hoy", "2026-09-03", "--usuario", "laura"], tmp_path)
    assert contexto.carpeta_salida == (tmp_path / "out" / "mcp").resolve()
    assert str(contexto.hoy) == "2026-09-03"
    assert contexto.usuario == "laura"


def test_no_trabaja_fuera_de_out(servidor: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no está dentro de out"):
        servidor.armar_contexto(["--salida", "datos"], tmp_path)
