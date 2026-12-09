"""Pruebas de config/reglas.yaml: que carga bien, que cada regla funciona y que un
archivo mal escrito da un error claro."""

from datetime import date
from pathlib import Path

import pytest

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.lectura import leer_maestro, validar_insumos
from registro_contratos.dominio.reglas import (
    Reglas,
    ReglasInvalidas,
    cargar_reglas,
    identificar_pais,
    monedas_en_texto,
    otras_monedas_en_texto,
    paises_por_domicilio,
    ruta_reglas,
    slug_cliente,
)
from registro_contratos.herramientas.base import SinArgumentos
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import leer_buzon

BUZON = RAIZ_PROYECTO / "datos" / "buzon"


def _romper(raiz: Path, viejo: str, nuevo: str) -> None:
    """Cambia un texto en la COPIA de reglas.yaml (nunca en el original)."""
    ruta = ruta_reglas(raiz)
    texto = ruta.read_bytes().decode("utf-8")
    assert viejo in texto, f"la prueba espera encontrar «{viejo}» en reglas.yaml"
    ruta.write_bytes(texto.replace(viejo, nuevo, 1).encode("utf-8"))


def _error_al_cargar(raiz: Path) -> str:
    with pytest.raises(ReglasInvalidas) as error:
        cargar_reglas(ruta_reglas(raiz))
    return str(error.value)


# --- El archivo real ---------------------------------------------------------------
def test_valores_del_plan(reglas: Reglas) -> None:
    assert reglas.umbral_revision == 0.8
    assert reglas.similitud_objeto == 0.9
    assert reglas.dias_alerta_vencimiento == 60
    assert reglas.fecha_corte == date(2026, 5, 30)
    assert reglas.empresa.nit == "900123456"
    assert set(reglas.paises) == {"CO", "EC", "PE", "PA", "HN"}
    assert set(reglas.monedas) == {"COP", "USD", "PEN", "PAB", "HNL"}


# --- País por identificador y por domicilio ----------------------------------------
@pytest.mark.parametrize(
    ("sigla", "digitos", "pais"),
    [
        ("NIT", "890900111", "CO"),  # Industrias Delta
        ("RUC", "1790012345001", "EC"),  # Corporación Andina
        ("RUC", "20512345678", "PE"),  # Minera Los Andes
        ("RUC", "155612345", "PA"),  # Logística del Istmo
        ("RTN", "08019995123456", "HN"),  # Agroexport Sula
        ("ruc", "20512345678", "PE"),  # la sigla en minúsculas también vale
        ("RUC", "123", None),  # muy corto: ningún país
        ("RUT", "761234567", None),  # sigla que no está en las reglas
    ],
)
def test_identificar_pais(reglas: Reglas, sigla: str, digitos: str, pais: str | None) -> None:
    assert identificar_pais(reglas, sigla, digitos) == pais


def test_todos_los_identificadores_del_maestro_tienen_su_pais(reglas: Reglas) -> None:
    siglas = {"CO": "NIT", "EC": "RUC", "PE": "RUC", "PA": "RUC", "HN": "RTN"}
    for fila in leer_maestro(RAIZ_PROYECTO).datos:
        assert identificar_pais(reglas, siglas[fila.pais], fila.nit_cliente) == fila.pais


@pytest.mark.parametrize(
    ("texto", "paises"),
    [
        ("con domicilio en Quito, Ecuador", {"EC"}),
        ("con domicilio en Bogotá D.C.", {"CO"}),
        ("con domicilio en BOGOTA", {"CO"}),  # sin tilde y en mayúsculas
        ("con domicilio en Lima, Perú", {"PE"}),
        ("con domicilio en Limatambo", set()),  # "Lima" debe ser una palabra completa
        ("sin domicilio escrito", set()),
    ],
)
def test_paises_por_domicilio(reglas: Reglas, texto: str, paises: set[str]) -> None:
    assert paises_por_domicilio(reglas, texto) == paises


# --- Monedas -----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("texto", "monedas"),
    [
        ("DOSCIENTOS SESENTA Y CINCO MILLONES DE PESOS M/CTE (COP $265.000.000)", {"COP"}),
        ("CIENTO VEINTE MIL DÓLARES DE LOS ESTADOS UNIDOS (USD 120,000.00)", {"USD"}),
        ("QUINIENTOS VEINTE MIL SOLES (PEN 520,000.00)", {"PEN"}),
        ("cien mil lempiras", {"HNL"}),
        ("S/ 10,000.00", {"PEN"}),  # palabra que termina en signo
        ("diez mil euros", set()),  # moneda que no está en las reglas
        ("SOLESMANIA", set()),  # "SOLES" debe ser una palabra completa
    ],
)
def test_monedas_en_texto(reglas: Reglas, texto: str, monedas: set[str]) -> None:
    assert monedas_en_texto(reglas, texto) == monedas


# --- Carpeta del cliente (slug) ----------------------------------------------------
def test_slug_reproduce_las_carpetas_del_maestro(reglas: Reglas) -> None:
    # Las 8 filas del maestro ya tienen su carpeta: la regla debe dar exactamente esa.
    for fila in leer_maestro(RAIZ_PROYECTO).datos:
        assert slug_cliente(reglas, fila.cliente) == fila.ruta_sharepoint.split("/")[2]


@pytest.mark.parametrize(
    ("nombre", "slug"),
    [
        ("INDUSTRIAS DELTA SAS", "industrias-delta"),  # mismo cliente, otra escritura (D7)
        ("Industrias Delta S.A.S.", "industrias-delta"),
        ("Agroexport Sula S. de R.L.", "agroexport-sula"),
        ("Empresas Públicas S.A. E.S.P.", "empresas-publicas"),  # dos sufijos seguidos
        ("Universidad del Valle del Río", "universidad-del-valle-del-rio"),  # sin sufijo
        ("S.A.S.", "sas"),  # si el nombre es solo un sufijo, no queda vacío
    ],
)
def test_slug_cliente(reglas: Reglas, nombre: str, slug: str) -> None:
    assert slug_cliente(reglas, nombre) == slug


# --- Archivo mal escrito -----------------------------------------------------------
def test_yaml_con_error_de_sintaxis(raiz_copia: Path) -> None:
    _romper(raiz_copia, "umbral_revision: 0.8", "umbral_revision: [0.8")
    assert _error_al_cargar(raiz_copia).startswith("config/reglas.yaml: no es un YAML válido")


def test_umbral_fuera_de_rango(raiz_copia: Path) -> None:
    _romper(raiz_copia, "umbral_revision: 0.8", "umbral_revision: 1.5")
    assert _error_al_cargar(raiz_copia) == (
        "config/reglas.yaml: umbral_revision: «1.5» debe ser menor o igual a 1"
    )


def test_falta_una_regla(raiz_copia: Path) -> None:
    _romper(raiz_copia, "dias_alerta_vencimiento: 60\n", "")
    assert "dias_alerta_vencimiento: falta este campo" in _error_al_cargar(raiz_copia)


def test_regla_desconocida(raiz_copia: Path) -> None:
    _romper(raiz_copia, "version: 2", "version: 2\numbral_revison: 0.7")  # mal escrito
    assert "umbral_revison: este campo no está en el esquema" in _error_al_cargar(raiz_copia)


def test_otras_monedas_no_puede_repetir_una_permitida(raiz_copia: Path) -> None:
    # D141: si «pesos» estuviera en las dos listas, no se sabría qué hacer con él.
    _romper(raiz_copia, "  - pesos mexicanos\n", "  - pesos mexicanos\n  - Pesos\n")
    assert "otras_monedas incluye «Pesos»" in _error_al_cargar(raiz_copia)


def test_otras_monedas_en_texto(reglas: Reglas) -> None:
    assert otras_monedas_en_texto(reglas, "UN MILLÓN DE PESOS MEXICANOS") == ["pesos mexicanos"]
    assert otras_monedas_en_texto(reglas, "DOSCIENTOS MILLONES DE PESOS M/CTE") == []


def test_fecha_de_corte_invalida(raiz_copia: Path) -> None:
    _romper(raiz_copia, "fecha_corte: 2026-05-30", "fecha_corte: 30/05/2026")
    assert "fecha_corte: la fecha «30/05/2026» debe tener el formato AAAA-MM-DD" in (
        _error_al_cargar(raiz_copia)
    )


def test_moneda_local_que_no_existe(raiz_copia: Path) -> None:
    _romper(raiz_copia, "moneda_local: PAB", "moneda_local: EUR")
    assert "«EUR» no es un valor permitido" in _error_al_cargar(raiz_copia)


def test_rangos_de_ruc_que_se_cruzan(raiz_copia: Path) -> None:
    panama = "digitos_max: {}\n    moneda_local: PAB"
    _romper(raiz_copia, panama.format(10), panama.format(11))  # el RUC de Panamá llega a 11
    assert "PE y PA usan RUC con rangos de dígitos que se cruzan (11-11 y 6-11)" in (
        _error_al_cargar(raiz_copia)
    )


def test_codigo_de_pais_desconocido(raiz_copia: Path) -> None:
    _romper(raiz_copia, "  HN:\n", "  XX:\n")
    assert "«XX» no es un valor permitido" in _error_al_cargar(raiz_copia)


def test_yaml_no_ejecuta_codigo(raiz_copia: Path) -> None:
    # Un archivo malicioso que intenta crear un objeto de Python: safe_load lo rechaza.
    ruta_reglas(raiz_copia).write_text("!!python/object/apply:os.system ['echo hola']\n", "utf-8")
    assert "no es un YAML válido" in _error_al_cargar(raiz_copia)


def test_archivo_que_no_existe(raiz_copia: Path) -> None:
    ruta_reglas(raiz_copia).unlink()
    assert _error_al_cargar(raiz_copia) == "config/reglas.yaml: el archivo no existe"


# --- Dónde se notan las reglas -----------------------------------------------------
def test_validar_datos_tambien_revisa_las_reglas(raiz_copia: Path) -> None:
    _romper(raiz_copia, "similitud_objeto: 0.9", "similitud_objeto: 0")
    errores = validar_insumos(raiz_copia).errores
    assert [(p.archivo, p.mensaje) for p in errores] == [
        ("config/reglas.yaml", "similitud_objeto: «0» debe ser mayor que 0")
    ]


def test_carpeta_del_cliente_que_no_coincide_es_sugerencia(raiz_copia: Path) -> None:
    maestro = raiz_copia / "datos" / "maestro-contratos.csv"
    texto = maestro.read_bytes().decode("utf-8")
    maestro.write_bytes(texto.replace("/clinica-san-rafael/", "/clinica/").encode("utf-8"))
    resumen = validar_insumos(raiz_copia)
    assert resumen.errores == []
    assert [p.mensaje for p in resumen.sugerencias] == [
        "CT-2026-012: la ruta «Contratos/2026/clinica/CT-2026-012.pdf» no sigue la estructura "
        "Contratos/2026/clinica-san-rafael/CT-2026-012.<ext>"
    ]


def test_herramienta_con_reglas_rotas_falla_con_mensaje_claro(raiz_copia: Path) -> None:
    _romper(raiz_copia, "umbral_revision: 0.8", "umbral_revision: alto")
    ctx = Contexto(raiz=raiz_copia, hoy=date(2026, 9, 3))
    resultado = leer_buzon(SinArgumentos(), ctx)
    assert resultado.error == (
        "config/reglas.yaml: umbral_revision: «alto» no es un número válido"
    )


def test_las_reglas_se_cargan_una_sola_vez(raiz_copia: Path) -> None:
    ctx = Contexto(raiz=raiz_copia, hoy=date(2026, 9, 3))
    primera = ctx.reglas()
    ruta_reglas(raiz_copia).unlink()  # aunque el archivo desaparezca, ya están en memoria
    assert ctx.reglas() is primera
