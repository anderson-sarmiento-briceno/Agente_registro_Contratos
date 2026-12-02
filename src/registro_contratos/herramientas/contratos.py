"""Las herramientas del registro de contratos, que el agente puede pedir por su nombre.

Cada herramienta es delgada: valida, llama al dominio y devuelve un Resultado. La lógica
del negocio está en dominio/ (principio 1). Se van agregando paso a paso:
  Paso 4  contratos_leer_buzon
  Paso 6  contratos_extraer
  Paso 7  contratos_validar
  Paso 8  contratos_confirmar_campo, contratos_registrar
  Paso 9  contratos_alertas, contratos_consultar_maestro
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from registro_contratos.dominio.buzon import (
    BuzonPendiente,
    documentos_del_mensaje,
    listar_pendientes,
)
from registro_contratos.dominio.extraccion.almacen import (
    CARPETA_EXTRACCIONES,
    guardar_extraccion,
    ids_en_extracciones,
)
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido
from registro_contratos.dominio.extraccion.extractor import DocumentoVacio, extraer_contrato
from registro_contratos.dominio.extraccion.fechas import FechaInvalida
from registro_contratos.dominio.extraccion.valores import CifraInvalida, MonedaDesconocida
from registro_contratos.dominio.lectura import leer_correo, leer_maestro
from registro_contratos.dominio.procesados import ARCHIVO_PROCESADOS, leer_procesados
from registro_contratos.herramientas.base import (
    REGISTRO,
    Argumentos,
    Resultado,
    SinArgumentos,
    exito,
)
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


# --- contratos_extraer (HU-2) ------------------------------------------------------
class ExtraerArgs(Argumentos):
    # El patrón solo deja letras minúsculas, números y guiones: así "../.." no pasa.
    mensaje_id: Annotated[
        str,
        Field(
            pattern=r"^[a-z0-9-]+$",
            max_length=64,
            description="Carpeta del mensaje dentro de datos/buzon/ (por ejemplo, msg-001)",
        ),
    ]


class ResultadoExtraccion(BaseModel):
    """Lo que ve el modelo: los campos con su confianza y cuáles van a revisión.
    No lleva el texto del contrato ni los nombres de los representantes (principio 5)."""

    model_config = ConfigDict(frozen=True)

    contrato: ContratoExtraido
    requiere_revision: list[str]  # campos con confianza < umbral (RN5)
    guardado_en: str  # ruta relativa a out/, para que la analista lo pueda abrir


def _resumir_extraccion(resultado: ResultadoExtraccion) -> str:
    """Frase del log: el número y cuántos campos quedaron en revisión, sin valores."""
    revision = ", ".join(resultado.requiere_revision) or "ninguno"
    return (
        f"{resultado.contrato.tipo_documento} {resultado.contrato.id_contrato.valor}; "
        f"en revisión: {revision}"
    )


@REGISTRO.herramienta(
    nombre="contratos_extraer",
    descripcion=(
        "Extrae los datos del contrato u otrosí adjunto a un mensaje: número, cliente, "
        "identificador, país, objeto, valor, moneda, fechas y póliza, cada uno con su "
        "confianza y el método con que se encontró. Lista los campos que requieren "
        "revisión (confianza menor a 0.8). La extracción queda guardada para los pasos "
        "siguientes. Un mensaje sin contrato devuelve un error con el motivo."
    ),
    argumentos=ExtraerArgs,
    resumir=_resumir_extraccion,
)
def extraer(args: ExtraerArgs, ctx: Contexto) -> Resultado[ResultadoExtraccion]:
    reglas = ctx.reglas()
    ctx.ruta_datos("buzon", args.mensaje_id)  # que la ruta no se salga de datos/

    # 1. El correo y su documento contractual (decidido por contenido, igual que el Paso 4).
    lectura = leer_correo(ctx.raiz, args.mensaje_id)
    if not lectura.datos:
        detalle = "; ".join(p.mensaje for p in lectura.errores) or "no existe"
        raise ErrorHerramienta(f"no se pudo leer el mensaje {args.mensaje_id}: {detalle}")
    correo = lectura.datos[0]
    documentos, motivos = documentos_del_mensaje(ctx.raiz, correo, reglas.siglas_identificador)
    if not documentos:
        raise ErrorHerramienta(
            f"el mensaje {args.mensaje_id} se rechaza (RN4): "
            f"{'; '.join(motivos) or 'no tiene adjuntos'}"
        )
    documento = documentos[0]

    # 2. Números ya usados, por si hay que generar un AUTO-<año>-<secuencia> (RN3).
    carpeta = ctx.ruta_out(CARPETA_EXTRACCIONES)
    ids_usados = {fila.id_contrato for fila in leer_maestro(ctx.raiz).datos}
    ids_usados |= ids_en_extracciones(carpeta, excepto=args.mensaje_id)

    # 3. La extracción. Un problema del texto se explica con un mensaje claro.
    try:
        extraccion = extraer_contrato(
            mensaje_id=args.mensaje_id,
            adjunto=documento.adjunto,
            texto=documento.texto,
            tipo_documento=documento.tipo,
            cuerpo_correo=correo.cuerpo,
            reglas=reglas,
            hoy=ctx.hoy,
            ids_existentes=ids_usados,
        )
    except (DocumentoVacio, FechaInvalida, CifraInvalida, MonedaDesconocida) as error:
        raise ErrorHerramienta(f"{documento.adjunto} de {args.mensaje_id}: {error}") from error

    # 4. Los representantes se tapan en el log de aquí en adelante; no viajan al modelo.
    ctx.nombres_sensibles.update(extraccion.nombres_sensibles)

    # 5. Se guarda para validar, confirmar y registrar (D3).
    ruta = guardar_extraccion(carpeta, extraccion.contrato)
    return exito(
        ResultadoExtraccion(
            contrato=extraccion.contrato,
            requiere_revision=extraccion.contrato.campos_baja_confianza(reglas.umbral_revision),
            guardado_en=ruta.relative_to(ctx.carpeta_salida.resolve()).as_posix(),
        )
    )
