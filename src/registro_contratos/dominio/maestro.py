"""Escribir en el maestro, archivar el documento y dejar el historial (HU-5).

Todo se escribe en la copia de trabajo, out/sharepoint/ (RN6):
    out/sharepoint/maestro-contratos.csv     la copia del maestro (nunca datos/)
    out/sharepoint/Contratos/<año>/<cliente>/<id_contrato>.<ext>   los documentos
    out/sharepoint/historial.jsonl           una línea por cada registro

Este módulo arma las filas y escribe archivos, pero NO decide la clasificación: eso ya lo
hizo clasificacion.py. Aquí solo se ejecuta lo decidido.
"""

import csv
import io
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
)

from registro_contratos.dominio.archivos import escribir_bytes_seguro, escribir_texto_seguro
from registro_contratos.dominio.clasificacion import (
    Diferencia,
    Revision,
    amplia_plazo_con_poliza,
)
from registro_contratos.dominio.extraccion.confianza import ContratoExtraido
from registro_contratos.dominio.modelos import (
    COLUMNAS_MAESTRO,
    EstadoPoliza,
    FilaMaestro,
    sin_claves_vacias,
)
from registro_contratos.dominio.reglas import Reglas, slug_cliente
from registro_contratos.dominio.validacion import describir_error_validacion

CARPETA_CONTRATOS = "Contratos"
ARCHIVO_HISTORIAL = "historial.jsonl"
MAXIMO_OBJETO = 200  # el máximo de la columna objeto (sección 10 del plan)

# Qué se hizo en el maestro con un mensaje. "descartar" (D143): la analista decidió cerrarlo
# sin registrarlo, con un motivo; el maestro no cambia.
AccionRegistro = Literal["insertar", "actualizar", "sin_cambios", "rechazar", "descartar"]


class RegistroInvalido(ValueError):
    """Lo decidido no se puede escribir (por ejemplo, una fila que el maestro rechazaría).
    El mensaje es para la analista."""


# --- La fila nueva (RN3) ------------------------------------------------------------
def fila_nueva(
    contrato: ContratoExtraido,
    *,
    comercial: str | None,
    ruta_documento: str,
    hoy: date,
) -> tuple[FilaMaestro, list[str]]:
    """La fila de un contrato nuevo y los avisos que deja (por ejemplo, si se recortó el
    objeto). Solo se llama cuando ya no hay campos en revisión."""
    valores = {nombre: _valor_obligatorio(contrato, nombre) for nombre in _CAMPOS_DEL_CONTRATO}
    avisos = []
    objeto, recortado = recortar_objeto(str(valores["objeto"]))
    if recortado:
        avisos.append(
            f"el objeto tenía más de {MAXIMO_OBJETO} caracteres y se recortó en el maestro; "
            "el texto completo está en el documento archivado"
        )
    requiere = valores["requiere_poliza"] is True
    datos = {
        **valores,
        "objeto": objeto,
        # RN9: un contrato nuevo con póliza la tiene pendiente hasta que llegue; sin póliza,
        # no aplica.
        "estado_poliza": "pendiente" if requiere else "no_aplica",
        "comercial": comercial or "",  # vacío si el remitente no está registrado (RN10)
        "ruta_sharepoint": ruta_documento,
        "fecha_registro": hoy,
        "fuente": "buzon",
    }
    return _validar_fila(datos), avisos


# Los campos de la fila que salen de la extracción (los demás los pone el registro).
_CAMPOS_DEL_CONTRATO: tuple[str, ...] = (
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
)


def _valor_obligatorio(contrato: ContratoExtraido, nombre: str) -> object:
    """El valor extraído. Si falta, no se inventa: se explica y no se registra."""
    campo = getattr(contrato, nombre)
    if campo is None or campo.valor is None:
        raise RegistroInvalido(f"falta el campo {nombre}: no se puede registrar sin él")
    valor: object = campo.valor
    return valor


def recortar_objeto(texto: str) -> tuple[str, bool]:
    """El objeto en una sola línea y con máximo 200 caracteres. Si hay que recortarlo, se
    corta en la última palabra completa y se termina en "…". Devuelve (texto, recortado)."""
    texto = " ".join(texto.split())  # sin saltos de línea ni espacios dobles
    if len(texto) <= MAXIMO_OBJETO:
        return texto, False
    corte = texto[: MAXIMO_OBJETO - 1]  # deja lugar para "…"
    if " " in corte:
        corte = corte.rsplit(" ", 1)[0]
    return corte.rstrip(" ,;:.") + "…", True


# --- La fila actualizada (RN2) ------------------------------------------------------
def fila_actualizada(fila: FilaMaestro, diferencias: Sequence[Diferencia]) -> FilaMaestro:
    """La fila del maestro con los cambios que encontró la clasificación.

    Las diferencias ya vienen en el formato del CSV ("520000.00", "2027-11-01"), así que
    se aplican sobre la fila en texto y el modelo las vuelve a revisar al crearla.
    No cambian: el número, el cliente, el comercial, la ruta (sigue apuntando al contrato
    principal, D6) ni la fecha de registro (la fila se registró ese día; el cambio queda
    en el historial)."""
    datos = fila.a_csv()
    for diferencia in diferencias:
        datos[diferencia.campo] = diferencia.ahora
    requiere = datos["requiere_poliza"] == "true"
    try:
        nuevo_fin = date.fromisoformat(datos["fecha_fin"])
    except ValueError as error:
        raise RegistroInvalido(f"fecha_fin «{datos['fecha_fin']}» no es válida") from error
    datos["estado_poliza"] = estado_poliza_actualizado(fila, requiere, nuevo_fin)
    return _validar_fila(datos)


def estado_poliza_actualizado(
    antes: FilaMaestro, requiere: bool, nuevo_fin: date
) -> EstadoPoliza:
    """El estado de la póliza después de un cambio (RN9):
    - ya no requiere póliza → no_aplica;
    - antes no la requería y ahora sí → pendiente (hay que pedirla);
    - se amplía el plazo de un contrato con póliza → pendiente (hay que ampliarla);
    - en otro caso, sigue como estaba."""
    if not requiere:
        return "no_aplica"
    if not antes.requiere_poliza or amplia_plazo_con_poliza(antes, nuevo_fin):
        return "pendiente"
    return antes.estado_poliza


def _validar_fila(datos: Mapping[str, object]) -> FilaMaestro:
    """Crea la fila con el MISMO modelo con que se lee el maestro: si no es válida, no se
    escribe (por ejemplo, requiere póliza pero no dice de qué tipo)."""
    try:
        return FilaMaestro.model_validate(datos)
    except ValidationError as error:
        detalle = "; ".join(describir_error_validacion(error))
        raise RegistroInvalido(
            f"la fila no cumple el formato del maestro ({detalle}); "
            "corrija el campo con contratos_confirmar_campo"
        ) from error


# --- Dónde se archiva el documento --------------------------------------------------
def ruta_documento_nuevo(contrato: ContratoExtraido, reglas: Reglas, extension: str) -> str:
    """Contratos/<año de inicio>/<carpeta del cliente>/<id_contrato>.<ext> (HU-5).
    "Industrias Delta S.A.S." → Contratos/2026/industrias-delta/CT-2026-015.txt"""
    inicio = _valor_obligatorio(contrato, "fecha_inicio")
    cliente = _valor_obligatorio(contrato, "cliente")
    id_contrato = _valor_obligatorio(contrato, "id_contrato")
    assert isinstance(inicio, date)  # el modelo ya garantiza el tipo
    carpeta = slug_cliente(reglas, str(cliente))
    return f"{CARPETA_CONTRATOS}/{inicio.year}/{carpeta}/{id_contrato}{extension}"


def ruta_documento_al_lado(fila: FilaMaestro, contrato: ContratoExtraido, extension: str) -> str:
    """Un documento que cambia un contrato que ya está se archiva AL LADO del contrato, sin
    reemplazarlo (D6): CT-2026-011_otrosi-1.txt. Si no es un otrosí numerado (por ejemplo,
    el contrato reenviado con otro valor), se usa el mensaje: CT-2026-012_msg-009.txt."""
    carpeta = PurePosixPath(fila.ruta_sharepoint).parent
    if contrato.tipo_documento == "otrosi" and contrato.numero_otrosi:
        nombre = f"{fila.id_contrato}_otrosi-{contrato.numero_otrosi}{extension}"
    elif contrato.tipo_documento == "acta_inicio":  # D145: CT-2026-006_acta-inicio.txt
        nombre = f"{fila.id_contrato}_acta-inicio{extension}"
    else:
        nombre = f"{fila.id_contrato}_{contrato.mensaje_id}{extension}"
    return (carpeta / nombre).as_posix()


def archivar(carpeta_sharepoint: Path, ruta_relativa: str, contenido: bytes) -> None:
    """Copia el documento a su lugar. Nunca reemplaza un documento DISTINTO que ya esté ahí
    (sería perder el original); si es el mismo, no hace nada (registrar dos veces)."""
    base = carpeta_sharepoint.resolve()
    destino = (base / ruta_relativa).resolve()
    if not destino.is_relative_to(base):
        raise RegistroInvalido(f"la ruta «{ruta_relativa}» se sale de la carpeta del archivo")
    if destino.exists():
        if destino.read_bytes() == contenido:
            return
        raise RegistroInvalido(
            f"ya hay otro documento archivado en {ruta_relativa}; no se reemplaza. "
            "Revise cuál es el correcto"
        )
    escribir_bytes_seguro(destino, contenido)


# --- La copia del maestro -----------------------------------------------------------
def escribir_maestro(ruta: Path, filas: Sequence[FilaMaestro]) -> None:
    """Escribe todas las filas en el CSV, de forma segura (temporal + reemplazo): si algo
    falla a mitad, el maestro anterior queda intacto. Se escribe el archivo completo
    porque un CSV no se puede "editar en el medio" sin reescribirlo."""
    salida = io.StringIO()
    # lineterminator="\n": el mismo fin de línea del original (LF, .gitattributes).
    escritor = csv.DictWriter(salida, fieldnames=COLUMNAS_MAESTRO, lineterminator="\n")
    escritor.writeheader()
    for fila in filas:
        escritor.writerow(fila.a_csv())
    escribir_texto_seguro(ruta, salida.getvalue())


# --- El historial -------------------------------------------------------------------
class EntradaHistorial(BaseModel):
    """Una línea de historial.jsonl: qué se hizo con un mensaje y qué cambió.
    Para una inserción, `cambios` trae todas las columnas (antes vacío): así el historial
    dice exactamente qué se escribió, aunque luego la fila cambie."""

    model_config = ConfigDict(frozen=True)

    ts: AwareDatetime  # el momento real del registro
    fecha: date  # la fecha de referencia de la ejecución (RN8)
    mensaje_id: str
    id_contrato: str | None
    accion: AccionRegistro
    cambios: list[Diferencia] = Field(default_factory=list)
    documento: str | None = None  # dónde quedó archivado el documento de este mensaje
    confirmados: list[str] = Field(default_factory=list)  # campos que confirmó la analista
    # Lo que quedó sin resolver y no bloqueó (un duplicado con un conflicto, por ejemplo).
    revision_sin_resolver: list[Revision] = Field(default_factory=list)
    # Solo al descartar (D143) y al marcar vigente la póliza adjunta (D144, solo `por`):
    # por qué y quién. En las demás líneas no aparecen.
    motivo: str | None = None
    por: str | None = None

    @model_serializer(mode="wrap")
    def _sin_campos_de_descarte_vacios(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, object]:
        """Las líneas que no son de un descarte quedan exactamente como antes del Paso 22."""
        return sin_claves_vacias(handler(self), "motivo", "por")


def cambios_de_insercion(fila: FilaMaestro) -> list[Diferencia]:
    """Todas las columnas de una fila nueva, con "antes" vacío."""
    return [Diferencia(campo=c, antes="", ahora=v) for c, v in fila.a_csv().items()]


def cambios_entre(antes: FilaMaestro, despues: FilaMaestro) -> list[Diferencia]:
    """Las columnas que cambiaron de verdad entre dos versiones de una fila. Incluye lo
    que el registro agrega por su cuenta, como el estado de la póliza (RN9)."""
    viejo, nuevo = antes.a_csv(), despues.a_csv()
    return [
        Diferencia(campo=c, antes=viejo[c], ahora=nuevo[c]) for c in viejo if viejo[c] != nuevo[c]
    ]


def agregar_al_historial(ruta: Path, entrada: EntradaHistorial) -> None:
    """Agrega una línea al final. El historial solo crece: nunca se reescribe ni se borra
    una línea (es la evidencia de cada cambio, sección 15 del plan)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("a", encoding="utf-8", newline="\n") as archivo:
        archivo.write(entrada.model_dump_json() + "\n")
