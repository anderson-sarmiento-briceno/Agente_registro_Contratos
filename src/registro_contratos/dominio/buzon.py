"""Revisión del buzón: qué mensajes están pendientes y qué trae cada uno (HU-1).

Para cada mensaje pendiente se arma un resumen CORTO. Lo que NO va en el resumen:
- el cuerpo del correo: es contenido externo (dato, nunca instrucción) y el modelo no
  lo necesita para decidir qué hacer (principio 6, RN11);
- el texto del contrato ni los nombres de los representantes legales (principio 5).
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from registro_contratos.dominio.documentos import detectar_documento
from registro_contratos.dominio.lectura import (
    ARCHIVO_COMERCIALES,
    leer_adjunto,
    leer_buzon,
    leer_comerciales,
)
from registro_contratos.dominio.modelos import Comercial, Correo
from registro_contratos.dominio.reglas import Reglas

TipoDocumentoMensaje = Literal["contrato", "otrosi", "acta_inicio", "ninguno"]


class MensajeBuzon(BaseModel):
    """Resumen de un mensaje pendiente, tal como lo verá el modelo."""

    model_config = ConfigDict(frozen=True)

    id: str
    de: str
    asunto: str
    fecha: datetime
    adjuntos: list[str]
    tiene_contrato: bool  # decidido por el CONTENIDO del adjunto, no por su nombre
    tipo_documento: TipoDocumentoMensaje
    adjunto_contrato: str | None  # el adjunto que trae el contrato u otrosí
    motivo: str  # por qué se decidió tiene_contrato, en palabras simples
    comercial: str | None  # nombre del comercial; None si el remitente no está registrado
    remitente_registrado: bool


class BuzonPendiente(BaseModel):
    """Lo que devuelve la revisión del buzón."""

    model_config = ConfigDict(frozen=True)

    mensajes: list[MensajeBuzon]  # los pendientes, en orden
    ya_procesados: list[str]  # ids que no se listan porque ya están en out/procesados.json
    avisos: list[str]  # problemas para contarle a la analista; ninguno detiene el lote


def listar_pendientes(raiz: Path, procesados: Collection[str], reglas: Reglas) -> BuzonPendiente:
    """Revisa todos los mensajes del buzón que no estén en `procesados`.

    Un mensaje con problemas no detiene a los demás: el problema va a `avisos` y se
    sigue con el siguiente (principio 8)."""
    buzon = leer_buzon(raiz)
    comerciales = leer_comerciales(raiz)
    avisos = [f"{p.archivo}: {p.mensaje}" for p in [*buzon.errores, *comerciales.errores]]
    por_email = {c.email.lower(): c for c in comerciales.datos}

    mensajes: list[MensajeBuzon] = []
    ya_procesados: list[str] = []
    for correo in buzon.datos:
        if correo.id in procesados:
            ya_procesados.append(correo.id)
            continue
        mensaje, avisos_del_mensaje = revisar_mensaje(
            raiz, correo, por_email, reglas.siglas_identificador
        )
        mensajes.append(mensaje)
        avisos.extend(avisos_del_mensaje)
    return BuzonPendiente(mensajes=mensajes, ya_procesados=ya_procesados, avisos=avisos)


def revisar_mensaje(
    raiz: Path,
    correo: Correo,
    comerciales_por_email: Mapping[str, Comercial],
    siglas: Sequence[str],
) -> tuple[MensajeBuzon, list[str]]:
    """Arma el resumen de un mensaje: qué documento trae y quién lo envió."""
    avisos: list[str] = []

    # 1. ¿Qué trae cada adjunto? Se lee el texto y se decide por su contenido.
    contractuales, motivos_no_contrato = documentos_del_mensaje(raiz, correo, siglas)

    # 2. Un mensaje trae un solo documento contractual (supuesto 18.2 del plan).
    if len(contractuales) > 1:
        nombres = ", ".join(d.adjunto for d in contractuales)
        avisos.append(
            f"{correo.id}: trae más de un documento contractual ({nombres}); "
            f"se toma solo el primero. Conviene pedir un documento por correo."
        )

    # 3. ¿Quién lo envió? Se busca el remitente en comerciales.json (RN10).
    comercial = comerciales_por_email.get(correo.de.lower())
    if comercial is None:
        avisos.append(
            f"{correo.id}: el remitente {correo.de} no está en {ARCHIVO_COMERCIALES}; "
            "el campo comercial quedará vacío para completarlo (RN10)"
        )

    if contractuales:
        documento = contractuales[0]
        tipo: TipoDocumentoMensaje = documento.tipo
        adjunto_contrato: str | None = documento.adjunto
        motivo = documento.motivo
    else:
        tipo = "ninguno"
        adjunto_contrato = None
        motivo = "; ".join(motivos_no_contrato) or "el correo no trae adjuntos"

    mensaje = MensajeBuzon(
        id=correo.id,
        de=correo.de,
        asunto=correo.asunto,
        fecha=correo.fecha,
        adjuntos=list(correo.adjuntos),
        tiene_contrato=bool(contractuales),
        tipo_documento=tipo,
        adjunto_contrato=adjunto_contrato,
        motivo=motivo,
        comercial=comercial.nombre if comercial else None,
        remitente_registrado=comercial is not None,
    )
    return mensaje, avisos


@dataclass(frozen=True)
class DocumentoContractual:
    """Un adjunto que es un contrato, un otrosí o un acta de inicio (D145), con su texto
    (para extraerlo)."""

    adjunto: str
    tipo: Literal["contrato", "otrosi", "acta_inicio"]
    motivo: str
    texto: str


def documentos_del_mensaje(
    raiz: Path, correo: Correo, siglas: Sequence[str]
) -> tuple[list[DocumentoContractual], list[str]]:
    """Revisa cada adjunto por su CONTENIDO. Devuelve los documentos contractuales (en
    orden) y, para los demás adjuntos, por qué no lo son. Lo usan la revisión del buzón
    (Paso 4) y la extracción (Paso 6), para que las dos decidan exactamente igual."""
    contractuales: list[DocumentoContractual] = []
    motivos_no_contrato: list[str] = []
    for nombre in correo.adjuntos:
        lectura = leer_adjunto(raiz, correo.id, nombre)
        if not lectura.datos:
            motivos_no_contrato.append(f"el adjunto {nombre} no se pudo leer o está vacío")
            continue
        texto = lectura.datos[0]
        deteccion = detectar_documento(texto, siglas)
        if deteccion.tipo == "otro":
            motivos_no_contrato.append(f"{nombre}: {deteccion.motivo}")
        else:
            contractuales.append(
                DocumentoContractual(nombre, deteccion.tipo, deteccion.motivo, texto)
            )
    return contractuales, motivos_no_contrato
