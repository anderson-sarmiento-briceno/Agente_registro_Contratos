"""Pruebas del acuse para el comercial (Paso 22, ajuste 4 de B13): el texto que pide la
regla de gobierno (punto 3), listo en out/acuses/ hasta que exista la integración con el
correo."""

from pathlib import Path

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import contexto_de_demo, procesar_buzon
from registro_contratos.dominio.acuses import NOTA_FINAL, generar_acuses
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.piloto import preparar_raiz


def _textos(ctx: Contexto, reglas: Reglas) -> dict[str, str]:
    return {a.mensaje_id: a.texto for a in generar_acuses(ctx.raiz, ctx.carpeta_salida, reglas)}


def test_cada_mensaje_procesado_tiene_su_acuse(buzon_procesado: Contexto, reglas: Reglas) -> None:
    textos = _textos(buzon_procesado, reglas)
    assert list(textos) == [f"msg-00{n}" for n in range(1, 7)]
    assert textos["msg-001"] == "\n".join(
        [
            "Para: lgomez@periferia-ficticia.com",
            "Asunto: Re: Contrato firmado - Industrias Delta - Implementación CRM · recibido",
            "",
            "Hola, Laura:",
            "",
            "Recibimos su correo del 2026-08-04.",
            "Quedó registrado en el maestro de contratos como CT-2026-015.",
            "La póliza del CT-2026-015 está pendiente (cumplimiento): envíela, o su "
            "ampliación, al buzón de contratos cuando la tenga.",
            "",
            NOTA_FINAL,
            "",
        ]
    )
    # Queda escrito, uno por mensaje.
    archivo = buzon_procesado.ruta_out("acuses", "msg-001.txt")
    assert archivo.read_text(encoding="utf-8") == textos["msg-001"]


def test_dice_como_se_clasifico(buzon_procesado: Contexto, reglas: Reglas) -> None:
    textos = _textos(buzon_procesado, reglas)
    assert "Se actualizó el contrato CT-2026-011 en el maestro." in textos["msg-003"]
    assert "Ya estaba en el maestro como CT-2026-012: no hubo cambios." in textos["msg-004"]
    # El rechazo explica por qué, sin el nombre del archivo adjunto.
    assert "No se registró: no es un contrato ni un otrosí" in textos["msg-005"]
    assert "cotizacion.txt" not in textos["msg-005"]
    # Un remitente que no es comercial registrado recibe un saludo sin nombre.
    assert "\nHola:\n" in textos["msg-006"]


def test_lo_pendiente_dice_que_esta_en_revision(tmp_path: Path, reglas: Reglas) -> None:
    """Sin procesar (por ejemplo, con campos en revisión): el plazo de 2 días hábiles."""
    raiz = preparar_raiz(tmp_path / "raiz")
    acuses = generar_acuses(raiz, raiz / "out", reglas)
    assert len(acuses) == 8
    assert all("Está en revisión" in a.texto for a in acuses)


def test_el_rechazo_no_nombra_archivos_de_configuracion(tmp_path: Path, reglas: Reglas) -> None:
    """msg-106 (México) se rechaza; el comercial no tiene por qué saber de reglas.yaml."""
    raiz = preparar_raiz(tmp_path / "raiz")
    base = contexto_de_demo(raiz / "out")
    ctx = Contexto(raiz=raiz, hoy=base.hoy, carpeta_out=raiz / "out", reloj=base.reloj)
    procesar_buzon(ctx)
    texto = _textos(ctx, reglas)["msg-106"]
    assert "reglas.yaml" not in texto
    assert "con el que el registro todavía no trabaja" in texto


def test_datos_no_se_toca(buzon_procesado: Contexto, reglas: Reglas) -> None:
    antes = sorted(p.name for p in (RAIZ_PROYECTO / "datos" / "buzon").iterdir())
    _textos(buzon_procesado, reglas)
    assert sorted(p.name for p in (RAIZ_PROYECTO / "datos" / "buzon").iterdir()) == antes
    assert not (RAIZ_PROYECTO / "datos" / "acuses").exists()
