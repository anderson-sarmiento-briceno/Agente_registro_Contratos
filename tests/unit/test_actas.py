"""Pruebas del acta de inicio (D145, Paso 22): se extrae el número y la fecha, se compara
con la fecha de inicio del maestro y, si es distinta, la analista decide. Usan el lote del
piloto (msg-105: acta del CT-2026-006 con la misma fecha) en una raíz temporal."""

import csv
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from registro_contratos.herramientas.base import REGISTRO, Json, Resultado
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.piloto import preparar_raiz

HOY = date(2026, 9, 3)
MOMENTO = datetime(2026, 9, 3, 15, 30, tzinfo=UTC)
ACTA_DEL_25 = """ACTA DE INICIO DEL CONTRATO No. CT-2026-006

En Cali, el veinticinco (25) de febrero de 2026, se reunieron las partes para dar inicio
formal a la ejecución del contrato.

Para constancia se firma por quienes intervinieron.
"""


@pytest.fixture
def ctx(tmp_path: Path) -> Contexto:
    raiz = preparar_raiz(tmp_path / "raiz")
    return Contexto(
        raiz=raiz, hoy=HOY, carpeta_out=raiz / "out", reloj=lambda: MOMENTO, usuario="laura"
    )


def _mensaje_con_acta(ctx: Contexto, mensaje_id: str, texto: str) -> None:
    """Agrega al buzón de la raíz temporal un correo con un acta (datos/ real no se toca)."""
    carpeta = ctx.raiz / "datos" / "buzon" / mensaje_id
    carpeta.mkdir(parents=True)
    correo = {
        "id": mensaje_id,
        "de": "amolina@periferia-ficticia.com",
        "para": "contratos@periferia-ficticia.com",
        "asunto": "[ACTA] acta de inicio",
        "fecha": "2026-09-02T15:00:00-05:00",
        "cuerpo": "Adjunto el acta de inicio.",
        "adjuntos": ["acta.txt"],
    }
    (carpeta / "correo.json").write_text(json.dumps(correo), encoding="utf-8")
    (carpeta / "acta.txt").write_text(texto, encoding="utf-8")


def _ejecutar(ctx: Contexto, nombre: str, **argumentos: object) -> Resultado[Json]:
    herramienta = REGISTRO.obtener(nombre)
    assert herramienta is not None
    if herramienta.requiere_confirmacion:
        return REGISTRO.ejecutar_aprobada(nombre, argumentos, ctx)
    return REGISTRO.ejecutar(nombre, argumentos, ctx)


def _llamar(ctx: Contexto, nombre: str, **argumentos: object) -> dict[str, object]:
    resultado = _ejecutar(ctx, nombre, **argumentos)
    assert resultado.ok and isinstance(resultado.data, dict), resultado.error
    return resultado.data


def _fila(ctx: Contexto, id_contrato: str) -> dict[str, str]:
    ruta = ctx.ruta_out("sharepoint", "maestro-contratos.csv")
    if not ruta.exists():  # sin registros, el maestro es el original
        ruta = ctx.raiz / "datos" / "maestro-contratos.csv"
    with ruta.open(encoding="utf-8", newline="") as archivo:
        return next(f for f in csv.DictReader(archivo) if f["id_contrato"] == id_contrato)


def test_el_buzon_lo_ofrece_como_acta_de_inicio(ctx: Contexto) -> None:
    buzon = _llamar(ctx, "contratos_leer_buzon")
    mensajes = buzon["mensajes"]
    assert isinstance(mensajes, list)
    acta = next(m for m in mensajes if isinstance(m, dict) and m["id"] == "msg-105")
    assert acta["tiene_contrato"] is True
    assert acta["tipo_documento"] == "acta_inicio"


def test_se_extraen_solo_el_numero_y_la_fecha(ctx: Contexto) -> None:
    extraccion = _llamar(ctx, "contratos_extraer", mensaje_id="msg-105")
    contrato = extraccion["contrato"]
    assert isinstance(contrato, dict)
    assert contrato["tipo_documento"] == "acta_inicio"
    assert isinstance(contrato["id_contrato"], dict)
    assert contrato["id_contrato"]["valor"] == "CT-2026-006"
    assert isinstance(contrato["fecha_inicio"], dict)
    assert contrato["fecha_inicio"]["valor"] == "2026-02-20"
    assert contrato["fecha_inicio"]["metodo"] == "acta_de_inicio"
    # Lo que el acta no trata queda en None: no se inventa ni se copia del maestro.
    for nombre in ("cliente", "nit_cliente", "pais", "valor", "fecha_fin", "tipo_poliza"):
        assert contrato[nombre] is None
    assert extraccion["requiere_revision"] == []


def test_con_la_misma_fecha_no_cambia_nada_y_se_archiva(ctx: Contexto) -> None:
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-105")
    validacion = _llamar(ctx, "contratos_validar", mensaje_id="msg-105")
    assert validacion["clasificacion"] == "duplicado"
    assert "acta de inicio del CT-2026-006" in str(validacion["motivo"])

    registro = _llamar(ctx, "contratos_registrar", mensaje_id="msg-105")
    assert registro["accion"] == "sin_cambios"
    assert registro["documento"] == (
        "Contratos/2026/universidad-del-valle-del-rio/CT-2026-006_acta-inicio.txt"
    )
    archivada = ctx.ruta_out("sharepoint", str(registro["documento"]))
    assert archivada.read_bytes() == (
        ctx.raiz / "datos" / "buzon" / "msg-105" / "acta.txt"
    ).read_bytes()
    assert _fila(ctx, "CT-2026-006")["fecha_inicio"] == "2026-02-20"


def test_con_otra_fecha_va_a_revision_y_no_se_registra_sola(ctx: Contexto) -> None:
    _mensaje_con_acta(ctx, "msg-120", ACTA_DEL_25)
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-120")
    validacion = _llamar(ctx, "contratos_validar", mensaje_id="msg-120")
    assert validacion["clasificacion"] == "actualizacion"
    assert validacion["requiere_revision"] == [
        {
            "campo": "fecha_inicio",
            "motivo": "el acta de inicio dice 2026-02-25 y el maestro 2026-02-20: confirme "
            "cuál es la fecha de inicio real",
        }
    ]
    avisos = validacion["avisos"]
    assert isinstance(avisos, list)
    assert any("revise también la fecha de fin" in str(a) for a in avisos)

    resultado = _ejecutar(ctx, "contratos_registrar", mensaje_id="msg-120")
    assert resultado.error is not None and resultado.error.startswith("requiere revisión")
    assert _fila(ctx, "CT-2026-006")["fecha_inicio"] == "2026-02-20"


def test_si_la_analista_acepta_la_fecha_del_acta_se_actualiza(ctx: Contexto) -> None:
    _mensaje_con_acta(ctx, "msg-120", ACTA_DEL_25)
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-120")
    tarjeta = REGISTRO.obtener("contratos_confirmar_campo")
    assert tarjeta is not None
    argumentos = {"mensaje_id": "msg-120", "campo": "fecha_inicio", "decision": "aceptar"}
    assert tarjeta.describir(argumentos, ctx).data == (
        "Se confirmará «2026-02-25» en fecha_inicio de CT-2026-006 (msg-120), el valor propuesto."
    )
    _llamar(ctx, "contratos_confirmar_campo", **argumentos)

    registro = _llamar(ctx, "contratos_registrar", mensaje_id="msg-120")
    assert registro["accion"] == "actualizar"
    assert registro["cambios"] == [
        {"campo": "fecha_inicio", "antes": "2026-02-20", "ahora": "2026-02-25"}
    ]
    assert _fila(ctx, "CT-2026-006")["fecha_inicio"] == "2026-02-25"


def test_si_la_analista_deja_la_del_maestro_no_cambia_nada(ctx: Contexto) -> None:
    _mensaje_con_acta(ctx, "msg-120", ACTA_DEL_25)
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-120")
    _llamar(
        ctx,
        "contratos_confirmar_campo",
        mensaje_id="msg-120",
        campo="fecha_inicio",
        decision="corregir",
        valor="2026-02-20",
    )
    registro = _llamar(ctx, "contratos_registrar", mensaje_id="msg-120")
    assert registro["accion"] == "sin_cambios"
    assert _fila(ctx, "CT-2026-006")["fecha_inicio"] == "2026-02-20"


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        (
            "ACTA DE INICIO DEL CONTRATO No. CT-2099-001\nEn Cali, el 1 de marzo de 2026.",
            "es un acta de inicio del CT-2099-001, que no está en el maestro",
        ),
        (
            "ACTA DE INICIO DEL CONTRATO No. CT-2026-006\nSe reunieron las partes.",
            "es un acta de inicio del CT-2026-006 que no dice la fecha",
        ),
    ],
)
def test_lo_que_no_se_puede_revisar_se_rechaza(ctx: Contexto, texto: str, motivo: str) -> None:
    _mensaje_con_acta(ctx, "msg-121", texto)
    _llamar(ctx, "contratos_extraer", mensaje_id="msg-121")
    validacion = _llamar(ctx, "contratos_validar", mensaje_id="msg-121")
    assert validacion["clasificacion"] == "rechazado"
    assert str(validacion["motivo"]).startswith(motivo)
