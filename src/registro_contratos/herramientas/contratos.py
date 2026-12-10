"""Las herramientas del registro de contratos, que el agente puede pedir por su nombre.

Cada herramienta es delgada: valida, llama al dominio y devuelve un Resultado. La lógica
del negocio está en dominio/ (principio 1). Se van agregando paso a paso:
  Paso 4  contratos_leer_buzon
  Paso 6  contratos_extraer
  Paso 7  contratos_validar
  Paso 8  contratos_confirmar_campo, contratos_registrar
  Paso 9  contratos_alertas, contratos_consultar_maestro
Son las 7 herramientas del plan: con el Paso 9 el registro queda completo.
  Paso 22 contratos_descartar (D143): la 8.ª, salida del piloto. La analista quería
          rechazar un reenvío y no había cómo: el agente lo convertía en otra acción.
"""

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from registro_contratos.dominio.alertas import (
    ARCHIVO_ALERTAS,
    Alertas,
    calcular_alertas,
    generar_reporte,
)
from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.dominio.buzon import (
    BuzonPendiente,
    documentos_del_mensaje,
    listar_pendientes,
)
from registro_contratos.dominio.clasificacion import (
    Diferencia,
    Validacion,
    clasificar,
    rechazar,
)
from registro_contratos.dominio.confirmacion import (
    ConfirmacionInvalida,
    confirmar,
    conservar_confirmados,
)
from registro_contratos.dominio.consulta import FiltroMaestro, consultar
from registro_contratos.dominio.extraccion.almacen import (
    CARPETA_EXTRACCIONES,
    ExtraccionDanada,
    guardar_extraccion,
    ids_en_extracciones,
    leer_extraccion,
)
from registro_contratos.dominio.extraccion.confianza import (
    ContratoExtraido,
    DecisionConfirmacion,
)
from registro_contratos.dominio.extraccion.extractor import DocumentoVacio, extraer_contrato
from registro_contratos.dominio.extraccion.fechas import FechaInvalida
from registro_contratos.dominio.extraccion.valores import CifraInvalida, MonedaDesconocida
from registro_contratos.dominio.lectura import (
    ARCHIVO_COMERCIALES,
    ARCHIVO_MAESTRO,
    CARPETA_BUZON,
    leer_comerciales,
    leer_correo,
    leer_maestro,
)
from registro_contratos.dominio.maestro import (
    ARCHIVO_HISTORIAL,
    AccionRegistro,
    EntradaHistorial,
    RegistroInvalido,
    agregar_al_historial,
    archivar,
    cambios_de_insercion,
    cambios_entre,
    escribir_maestro,
    fila_actualizada,
    fila_nueva,
    ruta_documento_al_lado,
    ruta_documento_nuevo,
)
from registro_contratos.dominio.modelos import (
    Clasificacion,
    Correo,
    EstadoPoliza,
    FechaIso,
    FilaMaestro,
    Moneda,
    Pais,
)
from registro_contratos.dominio.polizas_adjuntas import (
    Cobertura,
    evaluar_cobertura,
    polizas_del_mensaje,
)
from registro_contratos.dominio.procesados import (
    ARCHIVO_PROCESADOS,
    MensajeProcesado,
    leer_procesados,
    marcar_procesado,
)
from registro_contratos.herramientas.base import (
    REGISTRO,
    Argumentos,
    Resultado,
    SinArgumentos,
    exito,
)
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.errores import ErrorHerramienta

# La copia de trabajo del repositorio documental: out/sharepoint/ (RN6). La primera vez
# que se registra algo, contratos_registrar escribe ahí la copia del maestro de datos/.
CARPETA_SHAREPOINT = "sharepoint"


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
    ids_procesados = {mensaje_id for mensaje_id, _ in _procesados(ctx)}
    return exito(listar_pendientes(ctx.raiz, ids_procesados, ctx.reglas()))


# --- Piezas compartidas ------------------------------------------------------------
class ArgumentosMensaje(Argumentos):
    """Las herramientas que trabajan sobre UN mensaje reciben solo su id."""

    # El patrón solo deja letras minúsculas, números y guiones: así "../.." no pasa.
    mensaje_id: Annotated[
        str,
        Field(
            pattern=r"^[a-z0-9-]+$",
            max_length=64,
            description="Carpeta del mensaje dentro de datos/buzon/ (por ejemplo, msg-001)",
        ),
    ]


def _leer_correo(ctx: Contexto, mensaje_id: str) -> Correo:
    """El correo del mensaje, o un error claro si no existe o está dañado."""
    ctx.ruta_datos(CARPETA_BUZON, mensaje_id)  # que la ruta no se salga de datos/
    lectura = leer_correo(ctx.raiz, mensaje_id)
    if not lectura.datos:
        detalle = "; ".join(p.mensaje for p in lectura.errores) or "no existe"
        raise ErrorHerramienta(f"no se pudo leer el mensaje {mensaje_id}: {detalle}")
    return lectura.datos[0]


def maestro_vigente(ctx: Contexto) -> list[FilaMaestro]:
    """El maestro con el que se compara: la copia de trabajo de out/sharepoint/ si ya
    existe (ahí quedan los registros de esta sesión, Paso 8) y, si no, el original de
    datos/, que nunca se modifica (RN6).

    Un maestro con filas dañadas detiene la herramienta: si se saltara una fila, un
    contrato que ya existe parecería nuevo.

    Es pública porque también la usa la API para descargar el reporte de alertas de una
    conversación (Paso 16), sin pasar por el modelo."""
    copia = ctx.ruta_out(CARPETA_SHAREPOINT, ARCHIVO_MAESTRO)
    lectura = leer_maestro(ctx.raiz, copia if copia.exists() else None)
    if lectura.errores:
        detalle = "; ".join(f"{p.archivo}: {p.mensaje}" for p in lectura.errores)
        raise ErrorHerramienta(f"el maestro tiene errores ({detalle}); corríjalos antes de seguir")
    return lectura.datos


# --- contratos_extraer (HU-2) ------------------------------------------------------
class ExtraerArgs(ArgumentosMensaje):
    pass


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

    # 1. El correo y su documento contractual (decidido por contenido, igual que el Paso 4).
    correo = _leer_correo(ctx, args.mensaje_id)
    documentos, motivos = documentos_del_mensaje(ctx.raiz, correo, reglas.siglas_identificador)
    if not documentos:
        raise ErrorHerramienta(
            f"el mensaje {args.mensaje_id} se rechaza (RN4): "
            f"{'; '.join(motivos) or 'no tiene adjuntos'}"
        )
    documento = documentos[0]

    # 2. Números ya usados, por si hay que generar un AUTO-<año>-<secuencia> (RN3).
    carpeta = ctx.ruta_out(CARPETA_EXTRACCIONES)
    ids_usados = {fila.id_contrato for fila in maestro_vigente(ctx)}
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

    # 5. Si ya se había extraído, lo que confirmó la analista se conserva (Paso 8).
    contrato = _conservar_lo_confirmado(carpeta, extraccion.contrato)

    # 6. Se guarda para validar, confirmar y registrar (D3).
    ruta = guardar_extraccion(carpeta, contrato)
    return exito(
        ResultadoExtraccion(
            contrato=contrato,
            requiere_revision=contrato.campos_baja_confianza(reglas.umbral_revision),
            guardado_en=ruta.relative_to(ctx.carpeta_salida.resolve()).as_posix(),
        )
    )


def _conservar_lo_confirmado(carpeta: Path, nuevo: ContratoExtraido) -> ContratoExtraido:
    """Lleva a la extracción nueva los campos que la analista ya confirmó en la anterior.
    Si la anterior está dañada no se puede saber qué confirmó: se reemplaza y se avisa."""
    try:
        anterior = leer_extraccion(carpeta, nuevo.mensaje_id)
    except ExtraccionDanada:
        aviso = (
            "la extracción anterior estaba dañada y se reemplazó; si tenía campos "
            "confirmados, hay que confirmarlos de nuevo"
        )
        return nuevo.model_copy(update={"avisos": [*nuevo.avisos, aviso]})
    return conservar_confirmados(nuevo, anterior)


# --- contratos_validar (HU-3) ------------------------------------------------------
class ValidarArgs(ArgumentosMensaje):
    pass


def _resumir_validacion(validacion: Validacion) -> str:
    """Frase del log: la clasificación y cuántos campos, sin ningún valor del contrato."""
    return (
        f"{validacion.clasificacion} {validacion.id_contrato or '-'}; "
        f"revisión: {len(validacion.requiere_revision)}, "
        f"diferencias: {len(validacion.diferencias)}, avisos: {len(validacion.avisos)}"
    )


@REGISTRO.herramienta(
    nombre="contratos_validar",
    descripcion=(
        "Clasifica un mensaje ya extraído comparándolo con el maestro: nuevo, actualizacion "
        "(otrosí o cambios), duplicado (ya registrado sin cambios) o rechazado (no trae "
        "contrato). Devuelve el motivo, el contrato existente que coincide, los campos que "
        "requieren revisión con su motivo, las diferencias con el maestro y los avisos. "
        "Usa la extracción guardada por contratos_extraer; no recibe datos del contrato."
    ),
    argumentos=ValidarArgs,
    resumir=_resumir_validacion,
)
def validar(args: ValidarArgs, ctx: Contexto) -> Resultado[Validacion]:
    return exito(_clasificar_mensaje(ctx, args.mensaje_id).validacion)


@dataclass(frozen=True)
class _MensajeClasificado:
    """Lo que necesitan validar, confirmar y registrar: la decisión y la extracción."""

    validacion: Validacion
    contrato: ContratoExtraido | None  # None si se rechazó sin extraer (RN4)


def _clasificar_mensaje(ctx: Contexto, mensaje_id: str) -> _MensajeClasificado:
    """Clasifica un mensaje con el maestro de ESTE momento. Lo usan validar, confirmar y
    registrar: registrar vuelve a clasificar en vez de confiar en una validación vieja (D35)."""
    reglas = ctx.reglas()
    correo = _leer_correo(ctx, mensaje_id)

    # 1. Sin documento contractual se rechaza (RN4), aunque no se haya extraído nada.
    documentos, motivos = documentos_del_mensaje(ctx.raiz, correo, reglas.siglas_identificador)
    contrato: ContratoExtraido | None = None
    if not documentos:
        detalle = "; ".join(motivos) or "no tiene adjuntos"
        validacion = rechazar(mensaje_id, f"{detalle} (RN4)")
    else:
        # 2. La extracción GUARDADA (D3): el modelo no transporta los valores.
        contrato = _extraccion_guardada(ctx, mensaje_id)
        validacion = clasificar(contrato, maestro_vigente(ctx), reglas)

    # 3. El comercial que lo envió (RN10): si no está registrado, se avisa y no bloquea.
    por_email = {c.email.lower(): c for c in leer_comerciales(ctx.raiz).datos}
    comercial = por_email.get(correo.de.lower())
    avisos = list(validacion.avisos)
    if comercial is None:
        avisos.append(
            f"el remitente {correo.de} no está en {ARCHIVO_COMERCIALES}; "
            "el campo comercial quedará vacío para completarlo (RN10)"
        )
    validacion = validacion.model_copy(
        update={
            "comercial": comercial.nombre if comercial else None,
            "remitente_registrado": comercial is not None,
            "avisos": avisos,
        }
    )
    return _MensajeClasificado(validacion=validacion, contrato=contrato)


def _extraccion_guardada(ctx: Contexto, mensaje_id: str) -> ContratoExtraido:
    """La extracción de out/extracciones/, o un error claro si falta o está dañada."""
    try:
        contrato = leer_extraccion(ctx.ruta_out(CARPETA_EXTRACCIONES), mensaje_id)
    except ExtraccionDanada as error:
        raise ErrorHerramienta(f"la extracción guardada está dañada: {error}") from error
    if contrato is None:
        raise ErrorHerramienta(
            f"el mensaje {mensaje_id} todavía no se ha extraído: use primero contratos_extraer"
        )
    return contrato


def _procesados(ctx: Contexto) -> list[tuple[str, MensajeProcesado]]:
    """Lo que dice out/procesados.json. Si está dañado, se detiene: sin él no se sabe si un
    mensaje ya se registró, y adivinar podría registrarlo dos veces."""
    procesados = leer_procesados(ctx.ruta_out(ARCHIVO_PROCESADOS))
    if procesados.errores:
        detalle = "; ".join(p.mensaje for p in procesados.errores)
        raise ErrorHerramienta(
            f"{ARCHIVO_PROCESADOS} está dañado ({detalle}). Sin ese archivo no se puede "
            "saber qué mensajes faltan; revíselo antes de seguir."
        )
    return procesados.datos


# --- contratos_confirmar_campo (HU-4) ----------------------------------------------
# Los campos que se pueden confirmar: los mismos de CAMPOS_REVISABLES (una prueba lo
# verifica). Se escriben aquí como Literal para que el esquema que ve el modelo los liste.
CampoConfirmable = Literal[
    "id_contrato",
    "cliente",
    "nit_cliente",
    "pais",
    "objeto",
    "valor",
    "moneda",
    "fecha_inicio",
    "fecha_fin",
    "requiere_poliza",
    "tipo_poliza",
    # D144: este no es de la extracción. Se confirma DESPUÉS de registrar, cuando el correo
    # trae la póliza adjunta y cubre el contrato: pasa de «pendiente» a «vigente».
    "estado_poliza",
]
CAMPO_POLIZA_ADJUNTA = "estado_poliza"


class ConfirmarCampoArgs(ArgumentosMensaje):
    campo: Annotated[
        CampoConfirmable,
        Field(
            description=(
                "El campo que se confirma. estado_poliza solo después de registrar, cuando "
                "contratos_registrar avisó que la póliza adjunta cubre el contrato"
            )
        ),
    ]
    decision: Annotated[
        DecisionConfirmacion,
        Field(description="aceptar el valor propuesto, o corregir con el valor correcto"),
    ]
    valor: Annotated[
        str | None,
        Field(
            max_length=300,
            description=(
                "Solo al corregir: el valor correcto en el formato del maestro, por ejemplo "
                "2027-08-31, 0, true o cumplimiento;calidad"
            ),
        ),
    ] = None


class ResultadoConfirmacion(BaseModel):
    """Lo que se mostrará en la tarjeta de la analista y lo que ve el modelo."""

    model_config = ConfigDict(frozen=True)

    mensaje_id: str
    campo: str
    decision: DecisionConfirmacion
    valor_anterior: str | None
    valor_confirmado: str
    confirmado_por: str
    requiere_revision: list[str]  # los campos que todavía faltan por confirmar


def _resumir_confirmacion(resultado: ResultadoConfirmacion) -> str:
    """Frase del log: el campo y la decisión, sin el valor."""
    pendientes = ", ".join(resultado.requiere_revision) or "ninguno"
    return f"{resultado.campo}: {resultado.decision}; quedan en revisión: {pendientes}"


def _aplicar_confirmacion(args: ConfirmarCampoArgs, ctx: Contexto) -> ContratoExtraido:
    """Calcula la extracción con el campo confirmado, SIN guardarla. La usan la tarjeta
    (para mostrar qué se escribirá) y la herramienta (que además la guarda): así las dos
    revisan exactamente lo mismo."""
    # 1. Un mensaje ya registrado no se cambia: el maestro ya tiene esos valores.
    procesado = dict(_procesados(ctx)).get(args.mensaje_id)
    if procesado is not None:
        raise ErrorHerramienta(
            f"el mensaje {args.mensaje_id} ya se registró ({procesado.clasificacion}); "
            "sus campos ya no se pueden cambiar"
        )
    # 2. Se aplica sobre la extracción GUARDADA (D3): el modelo no transporta valores.
    contrato = _extraccion_guardada(ctx, args.mensaje_id)
    try:
        return confirmar(
            contrato,
            nombre=args.campo,
            decision=args.decision,
            valor=args.valor,
            confirmado_por=ctx.usuario,
            hoy=ctx.hoy,
            reglas=ctx.reglas(),
        )
    except ConfirmacionInvalida as error:
        raise ErrorHerramienta(str(error)) from error


def _tarjeta_confirmacion(args: ConfirmarCampoArgs, ctx: Contexto) -> str:
    """El texto de la tarjeta que la analista aprueba o rechaza (D76). Por ejemplo:
    «Se escribirá «2027-08-31» en fecha_fin de CM-2026-03 (msg-006); el documento decía
    «2027-07-31».»
    Lleva valores del contrato a propósito: la analista tiene que ver qué aprueba. Por eso
    este texto no va al log.

    El valor que se reemplaza se nombra por su origen (piloto, Paso 22): con «antes «X»» la
    analista entendía que X estaba en el maestro, cuando X es lo que leyó la extracción."""
    if args.campo == CAMPO_POLIZA_ADJUNTA:
        fila, cobertura = _poliza_por_confirmar(args, ctx)
        return (
            f"Se escribirá «vigente» en estado_poliza de {fila.id_contrato} "
            f"({args.mensaje_id}); el maestro dice «{fila.estado_poliza}». "
            f"Según el correo, {cobertura.explicacion}."
        )
    confirmado = _aplicar_confirmacion(args, ctx)
    decision = confirmado.confirmaciones[-1]
    contrato = confirmado.id_contrato.valor or "el contrato"
    donde = f"{args.campo} de {contrato} ({args.mensaje_id})"
    if args.decision == "aceptar":
        return f"Se confirmará «{decision.valor_confirmado}» en {donde}, el valor propuesto."
    origen = _origen_del_valor(confirmado)
    return f"Se escribirá «{decision.valor_confirmado}» en {donde}; {origen}."


def _origen_del_valor(confirmado: ContratoExtraido) -> str:
    """De dónde salía el valor que se reemplaza: del documento o de una confirmación anterior
    de la misma analista (si corrige dos veces el mismo campo)."""
    decision = confirmado.confirmaciones[-1]
    if decision.valor_anterior is None:
        return "el documento no lo decía"
    ya_confirmado = any(c.campo == decision.campo for c in confirmado.confirmaciones[:-1])
    if ya_confirmado:
        return f"antes se había confirmado «{decision.valor_anterior}»"
    return f"el documento decía «{decision.valor_anterior}»"


@REGISTRO.herramienta(
    nombre="contratos_confirmar_campo",
    descripcion=(
        "Confirma un campo en revisión de un mensaje ya extraído: aceptar el valor propuesto "
        "o corregirlo con el valor que dio la analista. El valor corregido se valida igual "
        "que uno extraído. Requiere la aprobación de la persona: al pedirla no se ejecuta; "
        "el sistema le muestra a la analista una tarjeta con lo que se va a escribir y solo "
        "se ejecuta si pulsa Aprobar. Su decisión llega después en un aviso del sistema, "
        "con los campos que siguen en revisión."
    ),
    argumentos=ConfirmarCampoArgs,
    requiere_confirmacion=True,
    resumir=_resumir_confirmacion,
    describir=_tarjeta_confirmacion,
)
def confirmar_campo(
    args: ConfirmarCampoArgs, ctx: Contexto
) -> Resultado[ResultadoConfirmacion]:
    if args.campo == CAMPO_POLIZA_ADJUNTA:
        return exito(_confirmar_poliza_adjunta(args, ctx))
    # 1 y 2. Se revisa y se aplica sobre la extracción guardada, y se vuelve a guardar.
    confirmado = _aplicar_confirmacion(args, ctx)
    guardar_extraccion(ctx.ruta_out(CARPETA_EXTRACCIONES), confirmado)

    # 3. Qué falta: se vuelve a clasificar (puede quedar algún conflicto con el maestro).
    validacion = _clasificar_mensaje(ctx, args.mensaje_id).validacion
    decision = confirmado.confirmaciones[-1]
    return exito(
        ResultadoConfirmacion(
            mensaje_id=args.mensaje_id,
            campo=decision.campo,
            decision=decision.decision,
            valor_anterior=decision.valor_anterior,
            valor_confirmado=decision.valor_confirmado,
            confirmado_por=decision.confirmado_por,
            requiere_revision=[r.campo for r in validacion.requiere_revision],
        )
    )


def _poliza_por_confirmar(args: ConfirmarCampoArgs, ctx: Contexto) -> tuple[FilaMaestro, Cobertura]:
    """D144: lo que revisan la tarjeta y la herramienta para marcar la póliza vigente. Es
    distinto de los demás campos: se hace sobre la fila YA registrada, y solo si la póliza
    adjunta al mismo correo cubre lo que exige el contrato. El modelo no da el valor: el
    único cambio posible es «vigente», y lo respalda la póliza."""
    if args.decision != "aceptar":
        raise ErrorHerramienta(
            "estado_poliza solo se confirma aceptando lo que dice la póliza adjunta "
            "(decision aceptar); otro estado se cambia directamente en el maestro"
        )
    procesado = dict(_procesados(ctx)).get(args.mensaje_id)
    if procesado is None or procesado.id_contrato is None:
        raise ErrorHerramienta(
            "el estado de la póliza se confirma sobre el contrato ya registrado: "
            f"registre primero {args.mensaje_id}"
        )
    fila = next((f for f in maestro_vigente(ctx) if f.id_contrato == procesado.id_contrato), None)
    if fila is None:
        raise ErrorHerramienta(f"el {procesado.id_contrato} ya no está en el maestro")
    polizas = polizas_del_mensaje(ctx.raiz, _leer_correo(ctx, args.mensaje_id), ctx.reglas())
    cobertura = evaluar_cobertura(polizas, fila)
    if cobertura is None:
        raise ErrorHerramienta(
            f"{args.mensaje_id} no trae una póliza adjunta que cambie el estado de la póliza "
            f"del {fila.id_contrato} (el maestro dice «{fila.estado_poliza}»)"
        )
    if not cobertura.cubre:
        raise ErrorHerramienta(f"{cobertura.explicacion}; la póliza sigue pendiente")
    return fila, cobertura


def _confirmar_poliza_adjunta(args: ConfirmarCampoArgs, ctx: Contexto) -> ResultadoConfirmacion:
    """Marca la póliza vigente en el maestro, archiva la póliza junto al contrato y deja la
    línea del historial: lo mismo que un registro, pero de un solo campo."""
    fila, cobertura = _poliza_por_confirmar(args, ctx)
    carpeta = ctx.ruta_out(CARPETA_SHAREPOINT)
    nueva = fila.model_copy(update={"estado_poliza": "vigente"})

    # 1. Las pólizas, al lado del contrato y sin reemplazar nada (D6):
    #    CT-2026-021_poliza_msg-107.txt
    rutas = []
    for adjunto in cobertura.adjuntos:
        nombre = Path(adjunto)
        ruta = (
            PurePosixPath(fila.ruta_sharepoint).parent
            / f"{fila.id_contrato}_{nombre.stem}_{args.mensaje_id}{nombre.suffix or '.txt'}"
        ).as_posix()
        origen = ctx.ruta_datos(CARPETA_BUZON, args.mensaje_id, adjunto)
        try:
            archivar(carpeta, ruta, origen.read_bytes())
        except (OSError, RegistroInvalido) as error:
            raise ErrorHerramienta(f"no se pudo archivar {adjunto}: {error}") from error
        rutas.append(ruta)

    # 2. El maestro y el historial.
    maestro = maestro_vigente(ctx)
    escribir_maestro(
        carpeta / ARCHIVO_MAESTRO,
        [nueva if f.id_contrato == fila.id_contrato else f for f in maestro],
    )
    agregar_al_historial(
        carpeta / ARCHIVO_HISTORIAL,
        EntradaHistorial(
            ts=ctx.reloj(),
            fecha=ctx.hoy,
            mensaje_id=args.mensaje_id,
            id_contrato=fila.id_contrato,
            accion="actualizar",
            cambios=cambios_entre(fila, nueva),
            documento=rutas[0] if rutas else None,
            confirmados=[CAMPO_POLIZA_ADJUNTA],
            por=ctx.usuario,
        ),
    )
    return ResultadoConfirmacion(
        mensaje_id=args.mensaje_id,
        campo=CAMPO_POLIZA_ADJUNTA,
        decision="aceptar",
        valor_anterior=fila.estado_poliza,
        valor_confirmado="vigente",
        confirmado_por=ctx.usuario,
        requiere_revision=[],
    )


# --- contratos_registrar (HU-5) ----------------------------------------------------
class RegistrarArgs(ArgumentosMensaje):
    pass


AccionResultado = Literal["insertar", "actualizar", "sin_cambios", "rechazar", "ya_procesado"]


class ResultadoRegistro(BaseModel):
    """Qué se hizo. No lleva el texto del contrato ni nombres de representantes."""

    model_config = ConfigDict(frozen=True)

    mensaje_id: str
    clasificacion: Clasificacion
    accion: AccionResultado
    id_contrato: str | None  # la fila del maestro afectada (None si se rechazó)
    documento: str | None = None  # dónde se archivó, relativo a out/sharepoint/
    cambios: list[Diferencia] = Field(default_factory=list)  # solo en una actualización
    estado_poliza: EstadoPoliza | None = None
    avisos: list[str] = Field(default_factory=list)


def _resumir_registro(resultado: ResultadoRegistro) -> str:
    """Frase del log: la acción, el contrato y cuántos campos cambiaron."""
    return f"{resultado.accion} {resultado.id_contrato or '-'}; cambios: {len(resultado.cambios)}"


@REGISTRO.herramienta(
    nombre="contratos_registrar",
    descripcion=(
        "Registra un mensaje ya extraído según su clasificación: nuevo inserta la fila en el "
        "maestro, actualizacion modifica la fila existente, duplicado y rechazado solo lo "
        "marcan como procesado. Archiva el documento y deja la línea del historial. Se "
        "niega mientras haya campos en revisión. Registrar dos veces no duplica nada."
    ),
    argumentos=RegistrarArgs,
    resumir=_resumir_registro,
)
def registrar(args: RegistrarArgs, ctx: Contexto) -> Resultado[ResultadoRegistro]:
    # 1. ¿Ya se procesó? Entonces no se toca nada (registrar dos veces no duplica, HU-5).
    procesados = _procesados(ctx)
    anterior = dict(procesados).get(args.mensaje_id)
    if anterior is not None:
        return exito(
            ResultadoRegistro(
                mensaje_id=args.mensaje_id,
                clasificacion=anterior.clasificacion,
                accion="ya_procesado",
                id_contrato=anterior.id_contrato,
                avisos=[f"el mensaje ya se procesó el {anterior.fecha}; no se cambió nada"],
            )
        )

    # 2. Se clasifica DE NUEVO, con el maestro de este momento (D35).
    clasificado = _clasificar_mensaje(ctx, args.mensaje_id)
    validacion = clasificado.validacion
    escribe = validacion.clasificacion in ("nuevo", "actualizacion")

    # 3. Lo dudoso no se registra sin la persona (principio 3, RN5).
    if escribe and validacion.requiere_revision:
        campos = ", ".join(r.campo for r in validacion.requiere_revision)
        raise ErrorHerramienta(
            f"requiere revisión: {campos}. Confirme cada campo con contratos_confirmar_campo "
            "antes de registrar"
        )

    # 4. Se escribe: primero el documento, luego el maestro.
    carpeta = ctx.ruta_out(CARPETA_SHAREPOINT)
    try:
        escrito = _escribir(ctx, validacion, clasificado.contrato, carpeta)
    except RegistroInvalido as error:
        raise ErrorHerramienta(str(error)) from error

    # 5. El historial y procesados, al final: solo se anota lo que de verdad se escribió.
    contrato = clasificado.contrato
    agregar_al_historial(
        carpeta / ARCHIVO_HISTORIAL,
        EntradaHistorial(
            ts=ctx.reloj(),
            fecha=ctx.hoy,
            mensaje_id=args.mensaje_id,
            id_contrato=escrito.id_contrato,
            accion=escrito.accion,
            cambios=escrito.cambios_historial,
            documento=escrito.documento,
            confirmados=contrato.campos_confirmados() if contrato else [],
            # Un duplicado con un conflicto no bloquea, pero queda anotado (Paso 8).
            revision_sin_resolver=[] if escribe else validacion.requiere_revision,
        ),
    )
    marcar_procesado(
        ctx.ruta_out(ARCHIVO_PROCESADOS),
        procesados,
        args.mensaje_id,
        MensajeProcesado(
            clasificacion=validacion.clasificacion, fecha=ctx.hoy, id_contrato=escrito.id_contrato
        ),
    )
    return exito(
        ResultadoRegistro(
            mensaje_id=args.mensaje_id,
            clasificacion=validacion.clasificacion,
            accion=escrito.accion,
            id_contrato=escrito.id_contrato,
            documento=escrito.documento,
            cambios=escrito.cambios,
            estado_poliza=escrito.estado_poliza,
            avisos=[
                *validacion.avisos,
                *escrito.avisos,
                *_aviso_de_poliza_adjunta(ctx, args.mensaje_id, escrito.fila),
            ],
        )
    )


@dataclass(frozen=True)
class _Escrito:
    """Lo que quedó escrito en out/sharepoint/ para un mensaje."""

    accion: AccionRegistro
    id_contrato: str | None
    documento: str | None = None
    cambios: list[Diferencia] = dataclass_field(default_factory=list)  # para el modelo
    cambios_historial: list[Diferencia] = dataclass_field(default_factory=list)
    estado_poliza: EstadoPoliza | None = None
    avisos: list[str] = dataclass_field(default_factory=list)
    fila: FilaMaestro | None = None  # la fila como quedó (para revisar la póliza adjunta)


def _aviso_de_poliza_adjunta(ctx: Contexto, mensaje_id: str, fila: FilaMaestro | None) -> list[str]:
    """D144: si el correo trae la póliza y cubre el contrato, se avisa cómo marcarla
    vigente (con la aprobación de la analista). Si no la cubre, se dice por qué. No cambia
    nada: el contrato queda registrado con la póliza «pendiente» (RN9)."""
    if fila is None:
        return []
    polizas = polizas_del_mensaje(ctx.raiz, _leer_correo(ctx, mensaje_id), ctx.reglas())
    cobertura = evaluar_cobertura(polizas, fila)
    if cobertura is None:
        return []
    if not cobertura.cubre:
        return [f"{cobertura.explicacion}; la póliza sigue pendiente"]
    return [
        f"el correo trae {cobertura.explicacion}. La póliza quedó «pendiente»: si la "
        "analista lo acepta, confirme estado_poliza con contratos_confirmar_campo "
        "(decision aceptar) para marcarla vigente"
    ]


def _escribir(
    ctx: Contexto, validacion: Validacion, contrato: ContratoExtraido | None, carpeta: Path
) -> _Escrito:
    """Ejecuta la clasificación: inserta, actualiza o no toca el maestro."""
    if validacion.clasificacion == "rechazado":
        return _Escrito(accion="rechazar", id_contrato=None)
    if validacion.clasificacion == "duplicado":
        if contrato is not None and contrato.tipo_documento == "acta_inicio":
            return _archivar_acta(ctx, validacion, contrato, carpeta)
        return _Escrito(accion="sin_cambios", id_contrato=validacion.id_contrato_existente)
    if contrato is None:  # nuevo y actualización siempre vienen de una extracción
        raise RegistroInvalido("falta la extracción del mensaje")

    maestro = maestro_vigente(ctx)
    contenido = _documento(ctx, contrato)
    extension = Path(contrato.adjunto).suffix or ".txt"
    if validacion.clasificacion == "nuevo":
        ruta = ruta_documento_nuevo(contrato, ctx.reglas(), extension)
        fila, avisos = fila_nueva(
            contrato, comercial=validacion.comercial, ruta_documento=ruta, hoy=ctx.hoy
        )
        if any(f.id_contrato == fila.id_contrato for f in maestro):
            raise RegistroInvalido(f"el {fila.id_contrato} ya está en el maestro")
        filas = [*maestro, fila]
        escrito = _Escrito(
            accion="insertar",
            id_contrato=fila.id_contrato,
            documento=ruta,
            cambios_historial=cambios_de_insercion(fila),
            estado_poliza=fila.estado_poliza,
            avisos=avisos,
            fila=fila,
        )
    else:
        por_id = {f.id_contrato: f for f in maestro}
        antes = por_id.get(validacion.id_contrato_existente or "")
        if antes is None:
            raise RegistroInvalido(
                f"el {validacion.id_contrato_existente} ya no está en el maestro"
            )
        ruta = ruta_documento_al_lado(antes, contrato, extension)
        fila = fila_actualizada(antes, validacion.diferencias)
        filas = [fila if f.id_contrato == fila.id_contrato else f for f in maestro]
        cambios = cambios_entre(antes, fila)  # incluye el estado de la póliza (RN9)
        escrito = _Escrito(
            accion="actualizar",
            id_contrato=fila.id_contrato,
            documento=ruta,
            cambios=cambios,
            cambios_historial=cambios,
            estado_poliza=fila.estado_poliza,
            fila=fila,
        )

    # Primero el documento: si falla, el maestro no se toca. Si luego falla el maestro,
    # el documento ya archivado no estorba (registrar de nuevo lo encuentra igual).
    archivar(carpeta, ruta, contenido)
    escribir_maestro(carpeta / ARCHIVO_MAESTRO, filas)
    return escrito


def _archivar_acta(
    ctx: Contexto, validacion: Validacion, acta: ContratoExtraido, carpeta: Path
) -> _Escrito:
    """D145: un acta de inicio que confirma la fecha del maestro no cambia ninguna fila,
    pero es la evidencia de que el contrato empezó: se archiva al lado del contrato
    (CT-2026-006_acta-inicio.txt)."""
    fila = next(
        (f for f in maestro_vigente(ctx) if f.id_contrato == validacion.id_contrato_existente),
        None,
    )
    if fila is None:
        raise RegistroInvalido(f"el {validacion.id_contrato_existente} ya no está en el maestro")
    ruta = ruta_documento_al_lado(fila, acta, Path(acta.adjunto).suffix or ".txt")
    archivar(carpeta, ruta, _documento(ctx, acta))
    return _Escrito(accion="sin_cambios", id_contrato=fila.id_contrato, documento=ruta)


def _documento(ctx: Contexto, contrato: ContratoExtraido) -> bytes:
    """Los bytes del adjunto, tal cual, para archivarlo sin cambiarle nada."""
    ruta = ctx.ruta_datos(CARPETA_BUZON, contrato.mensaje_id, contrato.adjunto)
    try:
        return ruta.read_bytes()
    except OSError as error:
        raise ErrorHerramienta(
            f"no se pudo leer {contrato.adjunto} de {contrato.mensaje_id} para archivarlo"
        ) from error


# --- contratos_descartar (D143, Paso 22) -------------------------------------------
class DescartarArgs(ArgumentosMensaje):
    motivo: Annotated[
        str,
        Field(
            min_length=3,
            max_length=300,
            description=(
                "Por qué la analista lo descarta, con sus palabras (por ejemplo: «es un "
                "reenvío con un valor equivocado; el comercial enviará el correcto»)"
            ),
        ),
    ]


class ResultadoDescarte(BaseModel):
    """Qué se hizo: el mensaje quedó cerrado sin tocar el maestro."""

    model_config = ConfigDict(frozen=True)

    mensaje_id: str
    accion: Literal["descartar"] = "descartar"
    id_contrato: str | None  # el número que traía, si se había extraído (solo para el historial)
    motivo: str
    descartado_por: str


def _resumir_descarte(resultado: ResultadoDescarte) -> str:
    """Frase del log: sin el motivo, que son palabras libres y pueden traer datos."""
    return f"descartar {resultado.id_contrato or '-'}"


def _revisar_descarte(args: DescartarArgs, ctx: Contexto) -> str | None:
    """Lo que revisan la tarjeta y la herramienta, igual en las dos: que el mensaje exista y
    que siga pendiente. Devuelve el número del contrato que traía, si ya se extrajo."""
    _leer_correo(ctx, args.mensaje_id)  # que exista (y que la ruta no se salga de datos/)
    procesado = dict(_procesados(ctx)).get(args.mensaje_id)
    if procesado is not None:
        raise ErrorHerramienta(
            f"el mensaje {args.mensaje_id} ya se procesó ({procesado.clasificacion}); "
            "no se puede descartar"
        )
    try:
        extraido = leer_extraccion(ctx.ruta_out(CARPETA_EXTRACCIONES), args.mensaje_id)
    except ExtraccionDanada:
        return None  # sin el número se puede descartar igual
    return extraido.id_contrato.valor if extraido else None


def _tarjeta_descarte(args: DescartarArgs, ctx: Contexto) -> str:
    """La tarjeta: «Se cerrará msg-103 (CT-2026-004) sin cambiar el maestro; motivo: «…».»"""
    id_contrato = _revisar_descarte(args, ctx)
    cual = f"{args.mensaje_id} ({id_contrato})" if id_contrato else args.mensaje_id
    return (
        f"Se cerrará {cual} sin cambiar el maestro y no volverá a aparecer como pendiente; "
        f"motivo: «{args.motivo}»."
    )


@REGISTRO.herramienta(
    nombre="contratos_descartar",
    descripcion=(
        "Cierra un mensaje pendiente SIN registrarlo, cuando la analista decide que no debe "
        "entrar al maestro (por ejemplo, un reenvío con un valor equivocado). El maestro no "
        "cambia; el mensaje queda procesado con el motivo y deja una línea en el historial. "
        "Úsala solo si la analista lo pide. Requiere su aprobación: al pedirla no se ejecuta; "
        "el sistema le muestra una tarjeta y solo se ejecuta si pulsa Aprobar."
    ),
    argumentos=DescartarArgs,
    requiere_confirmacion=True,
    resumir=_resumir_descarte,
    describir=_tarjeta_descarte,
)
def descartar(args: DescartarArgs, ctx: Contexto) -> Resultado[ResultadoDescarte]:
    # 1. Las mismas revisiones de la tarjeta, con el estado de ESTE momento.
    id_contrato = _revisar_descarte(args, ctx)

    # 2. El historial primero y procesados al final, como al registrar.
    agregar_al_historial(
        ctx.ruta_out(CARPETA_SHAREPOINT, ARCHIVO_HISTORIAL),
        EntradaHistorial(
            ts=ctx.reloj(),
            fecha=ctx.hoy,
            mensaje_id=args.mensaje_id,
            id_contrato=id_contrato,
            accion="descartar",
            motivo=args.motivo,
            por=ctx.usuario,
        ),
    )
    # En procesados cuenta como rechazado: no llegó al maestro. El motivo dice por qué.
    marcar_procesado(
        ctx.ruta_out(ARCHIVO_PROCESADOS),
        _procesados(ctx),
        args.mensaje_id,
        MensajeProcesado(
            clasificacion="rechazado",
            fecha=ctx.hoy,
            motivo=f"descartado por {ctx.usuario}: {args.motivo}",
        ),
    )
    return exito(
        ResultadoDescarte(
            mensaje_id=args.mensaje_id,
            id_contrato=id_contrato,
            motivo=args.motivo,
            descartado_por=ctx.usuario,
        )
    )


# --- contratos_alertas (HU-6) ------------------------------------------------------
class AlertasArgs(Argumentos):
    hoy: Annotated[
        FechaIso | None,
        Field(
            description=(
                "Fecha de referencia AAAA-MM-DD. Si no se da, se usa la fecha de la sesión"
            )
        ),
    ] = None


class ResultadoAlertas(BaseModel):
    """Lo que ve el modelo: dónde quedó el reporte y las listas de cada sección."""

    model_config = ConfigDict(frozen=True)

    guardado_en: str  # ruta relativa a out/
    alertas: Alertas


def _resumir_alertas(resultado: ResultadoAlertas) -> str:
    """Frase del log: solo cuántos contratos hay en cada sección."""
    a = resultado.alertas
    return (
        f"hoy {a.hoy}; vencen: {len(a.vencen)}, pólizas: {len(a.polizas_pendientes)}, "
        f"registrados: {len(a.registrados_desde_corte)}, vencidos: {len(a.vencidos)}, "
        f"sin comercial: {len(a.sin_comercial)}"
    )


@REGISTRO.herramienta(
    nombre="contratos_alertas",
    descripcion=(
        # Sin nombrar la ruta del archivo (Paso 18): el modelo le decía a la analista
        # "out/alertas.md", que no es donde ella lo ve. El reporte se baja desde la página.
        "Genera el reporte de alertas del maestro: contratos que vencen pronto, pólizas "
        "pendientes, contratos registrados desde la fecha de corte, contratos ya vencidos y "
        "contratos sin comercial asignado. Usa la copia de trabajo del maestro, con lo "
        "registrado en esta sesión. Solo lee el maestro. El reporte queda listo para que la "
        "analista lo descargue; no le indiques una ruta de archivo."
    ),
    argumentos=AlertasArgs,
    resumir=_resumir_alertas,
)
def alertas(args: AlertasArgs, ctx: Contexto) -> Resultado[ResultadoAlertas]:
    hoy = args.hoy or ctx.hoy  # RN8: la fecha se inyecta, nunca se lee del reloj
    calculadas = calcular_alertas(maestro_vigente(ctx), hoy, ctx.reglas())
    ruta = ctx.ruta_out(ARCHIVO_ALERTAS)
    escribir_texto_seguro(ruta, generar_reporte(calculadas))
    return exito(ResultadoAlertas(guardado_en=ARCHIVO_ALERTAS, alertas=calculadas))


# --- contratos_consultar_maestro (HU-7) --------------------------------------------
MAXIMO_FILAS_CONSULTA = 50  # para no gastar tokens del modelo con listas enormes (Paso 9)


class ConsultarArgs(Argumentos):
    cliente: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=100,
            description="Parte del nombre del cliente (sin importar tildes) o su NIT",
        ),
    ] = None
    pais: Annotated[Pais | None, Field(description="Código del país")] = None
    estado_poliza: Annotated[
        EstadoPoliza | None, Field(description="Estado de la póliza")
    ] = None
    vence_antes_de: Annotated[
        FechaIso | None,
        Field(description="Solo contratos cuya fecha de fin es anterior a esta (AAAA-MM-DD)"),
    ] = None


class ContratoResumido(BaseModel):
    """Una fila del maestro, sin la ruta del documento ni la fuente."""

    model_config = ConfigDict(frozen=True)

    id_contrato: str
    cliente: str
    pais: Pais
    objeto: str
    valor: Decimal
    moneda: Moneda
    fecha_inicio: date
    fecha_fin: date
    requiere_poliza: bool
    estado_poliza: EstadoPoliza
    comercial: str


class ResultadoConsulta(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int  # cuántas filas cumplen el filtro
    contratos: list[ContratoResumido]  # hasta MAXIMO_FILAS_CONSULTA
    avisos: list[str] = Field(default_factory=list)


def _resumir_consulta(resultado: ResultadoConsulta) -> str:
    """Frase del log: cuántas filas, sin los filtros (podrían traer el nombre del cliente)."""
    return f"{resultado.total} contratos, {len(resultado.contratos)} devueltos"


@REGISTRO.herramienta(
    nombre="contratos_consultar_maestro",
    descripcion=(
        "Busca contratos en el maestro (la copia de trabajo, con lo registrado en esta "
        "sesión). Filtros opcionales y combinables: cliente (parte del nombre o el NIT), "
        "país, estado de la póliza y vence_antes_de. Devuelve las filas resumidas, ordenadas "
        f"por fecha de fin, hasta {MAXIMO_FILAS_CONSULTA}. Solo lee."
    ),
    argumentos=ConsultarArgs,
    resumir=_resumir_consulta,
)
def consultar_maestro(args: ConsultarArgs, ctx: Contexto) -> Resultado[ResultadoConsulta]:
    filtro = FiltroMaestro(
        cliente=args.cliente,
        pais=args.pais,
        estado_poliza=args.estado_poliza,
        vence_antes_de=args.vence_antes_de,
    )
    filas = consultar(maestro_vigente(ctx), filtro)
    avisos = []
    if len(filas) > MAXIMO_FILAS_CONSULTA:
        avisos.append(
            f"hay {len(filas) - MAXIMO_FILAS_CONSULTA} contratos más que cumplen el filtro; "
            "afine la búsqueda para verlos"
        )
    return exito(
        ResultadoConsulta(
            total=len(filas),
            contratos=[
                # Las columnas que no están en ContratoResumido (ruta, fuente…) se ignoran.
                ContratoResumido.model_validate(fila.model_dump())
                for fila in filas[:MAXIMO_FILAS_CONSULTA]
            ],
            avisos=avisos,
        )
    )
