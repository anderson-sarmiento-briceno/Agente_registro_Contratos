"""Las herramientas del registro de contratos, que el agente puede pedir por su nombre.

Cada herramienta es delgada: valida, llama al dominio y devuelve un Resultado. La lógica
del negocio está en dominio/ (principio 1). Se van agregando paso a paso:
  Paso 4  contratos_leer_buzon        ← este paso
  Paso 6  contratos_extraer
  Paso 7  contratos_validar
  Paso 8  contratos_confirmar_campo, contratos_registrar
  Paso 9  contratos_alertas, contratos_consultar_maestro
"""

from registro_contratos.dominio.buzon import BuzonPendiente, listar_pendientes
from registro_contratos.dominio.procesados import ARCHIVO_PROCESADOS, leer_procesados
from registro_contratos.herramientas.base import REGISTRO, Resultado, SinArgumentos, exito
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.errores import ErrorHerramienta


# --- contratos_leer_buzon (HU-1) ---------------------------------------------------
def _resumir_buzon(buzon: BuzonPendiente) -> str:
    """Frase del log: solo cantidades, ningún dato del contenido."""
    con_contrato = sum(1 for m in buzon.mensajes if m.tiene_contrato)
    return (
        f"{len(buzon.mensajes)} pendientes, {con_contrato} con contrato, "
        f"{len(buzon.ya_procesados)} ya procesados, {len(buzon.avisos)} avisos"
    )


@REGISTRO.herramienta(
    nombre="contratos_leer_buzon",
    descripcion=(
        "Lista los mensajes pendientes del buzón de contratos: remitente, asunto, fecha, "
        "adjuntos, si traen un contrato u otrosí (decidido por el contenido) y el comercial "
        "que lo envió. No devuelve el cuerpo del correo ni el texto del contrato."
    ),
    argumentos=SinArgumentos,
    resumir=_resumir_buzon,
)
def leer_buzon(args: SinArgumentos, ctx: Contexto) -> Resultado[BuzonPendiente]:
    procesados = leer_procesados(ctx.ruta_out(ARCHIVO_PROCESADOS))
    if procesados.errores:
        detalle = "; ".join(p.mensaje for p in procesados.errores)
        raise ErrorHerramienta(
            f"{ARCHIVO_PROCESADOS} está dañado ({detalle}). Sin ese archivo no se puede "
            "saber qué mensajes faltan; revíselo antes de seguir."
        )
    ids_procesados = {mensaje_id for mensaje_id, _ in procesados.datos}
    return exito(listar_pendientes(ctx.raiz, ids_procesados, ctx.reglas()))
