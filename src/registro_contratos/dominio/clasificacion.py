"""¿Es nuevo, una actualización, un duplicado o se rechaza? (HU-3, reglas RN1 a RN5)

Se compara la extracción guardada con el maestro. Primero se busca SI YA EXISTE el
contrato, de la señal más fuerte a la más débil:
  1. el mismo número de contrato (id_contrato);
  2. el mismo NIT con el mismo valor, inicio y fin (un reenvío sin número o con el
     número mal escrito);
  3. el mismo NIT con un objeto parecido (similitud >= 0.9 de reglas.yaml).
Si lo encuentra: sin cambios es DUPLICADO (RN1); con cambios, o si es un otrosí, es
ACTUALIZACIÓN (RN2). Si no lo encuentra, es NUEVO (RN3), con un aviso si el cliente ya
tiene otros contratos, para que la analista confirme que no es el mismo.

Lo que se compara para decir "cambió": valor, moneda, fechas y póliza. NO se comparan
el nombre del cliente (puede venir escrito distinto: D7) ni el objeto (en el maestro
es un título corto y en el contrato un párrafo: siempre "cambiaría").
El NIT y el país sí se revisan, pero como CONFLICTO: si el maestro dice otra cosa,
alguien debe mirarlo (RN5).

Este módulo no lee archivos ni sabe del modelo: recibe datos y devuelve la decisión.
"""

from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from registro_contratos.dominio.extraccion.confianza import (
    CampoBase,
    CampoExtraido,
    ContratoExtraido,
)
from registro_contratos.dominio.modelos import Clasificacion, FilaMaestro, texto_csv
from registro_contratos.dominio.reglas import Reglas
from registro_contratos.dominio.texto import similitud

# "nit_unico" (D141): un otrosí que no dice el número, de un cliente con un solo contrato.
Coincidencia = Literal["id_contrato", "nit_valor_fechas", "nit_objeto", "nit_unico"]

# Los campos que, si cambian, son una actualización. En este orden se listan las diferencias.
CAMPOS_COMPARADOS: tuple[str, ...] = (
    "valor",
    "moneda",
    "fecha_inicio",
    "fecha_fin",
    "requiere_poliza",
    "tipo_poliza",
)
# Los que deciden un duplicado (RN1): mismo valor, mismo inicio y mismo fin.
CAMPOS_DE_DUPLICADO: tuple[str, ...] = ("valor", "fecha_inicio", "fecha_fin")


class Revision(BaseModel):
    """Un campo que la analista debe confirmar, y por qué."""

    model_config = ConfigDict(frozen=True)

    campo: str
    motivo: str


class Diferencia(BaseModel):
    """Un campo que cambia en el maestro. Los valores van como texto, en el formato del
    CSV ("2027-11-01", "520000.00"), para que se lean igual que en el archivo."""

    model_config = ConfigDict(frozen=True)

    campo: str
    antes: str
    ahora: str


class Validacion(BaseModel):
    """La decisión sobre un mensaje, tal como la verá el modelo y la analista."""

    model_config = ConfigDict(frozen=True)

    mensaje_id: str
    clasificacion: Clasificacion
    motivo: str  # por qué se clasificó así, en una frase
    id_contrato: str | None  # el número del documento (None si se rechazó sin extraer)
    id_contrato_existente: str | None = None  # la fila del maestro que coincide
    coincidencia: Coincidencia | None = None  # cómo se encontró esa fila
    requiere_revision: list[Revision] = Field(default_factory=list)
    diferencias: list[Diferencia] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    # Del remitente (RN10). Los pone la herramienta, que es la que lee comerciales.json.
    comercial: str | None = None
    remitente_registrado: bool = True


def rechazar(mensaje_id: str, motivo: str, id_contrato: str | None = None) -> Validacion:
    """Un mensaje que no se registra (RN4), con el motivo para contárselo a la analista."""
    return Validacion(
        mensaje_id=mensaje_id, clasificacion="rechazado", motivo=motivo, id_contrato=id_contrato
    )


def clasificar(
    contrato: ContratoExtraido, maestro: Sequence[FilaMaestro], reglas: Reglas
) -> Validacion:
    """Aplica RN1 a RN5 a una extracción. `maestro` es la lista de filas vigentes."""
    if contrato.tipo_documento == "acta_inicio":
        return _clasificar_acta_de_inicio(contrato, maestro)
    id_documento = contrato.id_contrato.valor
    encontrada = _buscar_en_maestro(contrato, maestro, reglas)

    # D141: un otrosí que NO dice el número del contrato (el número se generó: AUTO-…).
    # Si el cliente tiene un solo contrato en el maestro, es ese; si tiene varios, no se
    # adivina: se rechaza con los candidatos, para pedirle el número al comercial.
    sin_numero = contrato.id_contrato.metodo == "generado"
    if contrato.tipo_documento == "otrosi" and sin_numero and encontrada is None:
        del_cliente = _filas_del_cliente(contrato, maestro)
        if len(del_cliente) > 1:
            ids = ", ".join(fila.id_contrato for fila in del_cliente)
            return rechazar(
                contrato.mensaje_id,
                f"es un otrosí que no dice el número del contrato, y el cliente tiene varios "
                f"en el maestro ({ids}): pida el número al comercial (RN2)",
                id_documento,
            )
        if del_cliente:
            encontrada = (
                del_cliente[0],
                "nit_unico",
                "como el único contrato del cliente (el otrosí no dice el número)",
            )

    # Un otrosí se reconoce por el número del contrato que modifica (o, sin número, por
    # ser el único contrato del cliente).
    otrosi_sin_contrato = encontrada is None or encontrada[1] not in ("id_contrato", "nit_unico")
    if contrato.tipo_documento == "otrosi" and otrosi_sin_contrato:
        return rechazar(
            contrato.mensaje_id,
            f"es un otrosí del {id_documento}, que no está en el maestro: "
            "no hay una fila que actualizar (RN2)",
            id_documento,
        )
    if encontrada is None:
        return _nuevo(contrato, maestro, reglas)

    fila, coincidencia, detalle = encontrada
    diferencias = _diferencias(contrato, fila)
    conflictos = _conflictos(contrato, fila, coincidencia)
    avisos = [*contrato.avisos, *_avisos_de_poliza(contrato, fila, diferencias)]

    if not diferencias and contrato.tipo_documento == "contrato":
        # Duplicado: no se escribe nada, así que los campos dudosos no importan. Solo
        # se muestran los conflictos (por ejemplo, el mismo número con otro NIT).
        return Validacion(
            mensaje_id=contrato.mensaje_id,
            clasificacion="duplicado",
            motivo=f"el {fila.id_contrato} ya está en el maestro {detalle}, sin cambios (RN1)",
            id_contrato=id_documento,
            id_contrato_existente=fila.id_contrato,
            coincidencia=coincidencia,
            requiere_revision=conflictos,
            avisos=avisos,
        )

    sin_otrosi: list[Revision] = []
    if contrato.tipo_documento == "otrosi":
        numero = f" {contrato.numero_otrosi}" if contrato.numero_otrosi else ""
        motivo = f"es el otrosí{numero} del {fila.id_contrato}, que está en el maestro"
        if coincidencia == "nit_unico":
            motivo += f" {detalle}"  # que la analista sepa que se dedujo el número
        motivo += " (RN2)"
        if not diferencias:
            avisos.append("el otrosí no cambia ningún campo del maestro")
    else:
        cambian = ", ".join(d.campo for d in diferencias)
        motivo = f"el {fila.id_contrato} ya está en el maestro {detalle}; cambian: {cambian} (RN2)"
        sin_otrosi = _valor_cambia_sin_otrosi(contrato, diferencias)
    return Validacion(
        mensaje_id=contrato.mensaje_id,
        clasificacion="actualizacion",
        motivo=motivo,
        id_contrato=id_documento,
        id_contrato_existente=fila.id_contrato,
        coincidencia=coincidencia,
        requiere_revision=[*_dudosos(contrato, reglas), *conflictos, *sin_otrosi],
        diferencias=diferencias,
        avisos=avisos,
    )


def _clasificar_acta_de_inicio(
    acta: ContratoExtraido, maestro: Sequence[FilaMaestro]
) -> Validacion:
    """D145: un acta de inicio dice desde cuándo corre un contrato que ya está en el maestro.
    - Sin número, o de un contrato que no está: se rechaza (no se adivina de cuál es).
    - Con la misma fecha de inicio: no cambia nada (como un duplicado); se archiva.
    - Con otra fecha: la fecha de inicio va a revisión. La analista decide cuál es la real;
      el maestro solo cambia con su confirmación (principio 3).
    La fecha de fin no se recalcula: si el plazo corre desde el acta, se avisa para que la
    analista la revise (no se inventa un valor)."""
    numero = acta.id_contrato.valor
    if numero is None:
        return rechazar(
            acta.mensaje_id,
            "es un acta de inicio que no dice el número del contrato: pídaselo al comercial",
        )
    fila = next((f for f in maestro if f.id_contrato == numero), None)
    if fila is None:
        return rechazar(
            acta.mensaje_id,
            f"es un acta de inicio del {numero}, que no está en el maestro: no hay una fila "
            "que revisar (RN2)",
            numero,
        )
    inicio = acta.fecha_inicio.valor if acta.fecha_inicio else None
    if inicio is None:
        return rechazar(
            acta.mensaje_id, f"es un acta de inicio del {numero} que no dice la fecha", numero
        )
    if inicio == fila.fecha_inicio:
        return Validacion(
            mensaje_id=acta.mensaje_id,
            clasificacion="duplicado",
            motivo=f"es el acta de inicio del {numero}: confirma la fecha de inicio que ya "
            f"tiene el maestro ({inicio.isoformat()}); no cambia nada y se archiva con el "
            "contrato (RN1)",
            id_contrato=numero,
            id_contrato_existente=numero,
            coincidencia="id_contrato",
            avisos=list(acta.avisos),
        )

    diferencia = Diferencia(
        campo="fecha_inicio", antes=texto_csv(fila.fecha_inicio), ahora=texto_csv(inicio)
    )
    confirmada = acta.fecha_inicio is not None and (
        acta.fecha_inicio.metodo == "confirmado_por_persona"
    )
    revision = [] if confirmada else [
        Revision(
            campo="fecha_inicio",
            motivo=f"el acta de inicio dice {diferencia.ahora} y el maestro "
            f"{diferencia.antes}: confirme cuál es la fecha de inicio real",
        )
    ]
    return Validacion(
        mensaje_id=acta.mensaje_id,
        clasificacion="actualizacion",
        motivo=f"es el acta de inicio del {numero}, con una fecha de inicio distinta a la del "
        "maestro (RN2)",
        id_contrato=numero,
        id_contrato_existente=numero,
        coincidencia="id_contrato",
        requiere_revision=revision,
        diferencias=[diferencia],
        avisos=[
            *acta.avisos,
            f"si el plazo del {numero} corre desde el acta, revise también la fecha de fin "
            f"(hoy {fila.fecha_fin.isoformat()}): no se recalcula sola",
        ],
    )


def _valor_cambia_sin_otrosi(
    contrato: ContratoExtraido, diferencias: list[Diferencia]
) -> list[Revision]:
    """D141: un CONTRATO (no un otrosí) que cambia el valor de uno que ya está en el
    maestro suele ser un reenvío de una versión vieja o un error: el valor va a revisión.
    Un cambio de valor de verdad llega con un otrosí. Si la analista ya confirmó el valor,
    deja de bloquear (igual que los conflictos)."""
    if contrato.valor is not None and contrato.valor.metodo == "confirmado_por_persona":
        return []
    cambio = next((d for d in diferencias if d.campo == "valor"), None)
    if cambio is None:
        return []
    return [
        Revision(
            campo="valor",
            motivo=f"el documento no es un otrosí y cambia el valor del maestro "
            f"({cambio.antes} → {cambio.ahora}): confirme que el cambio es real",
        )
    ]


# --- Buscar el contrato en el maestro ------------------------------------------------
def _buscar_en_maestro(
    contrato: ContratoExtraido, maestro: Sequence[FilaMaestro], reglas: Reglas
) -> tuple[FilaMaestro, Coincidencia, str] | None:
    """La fila que es el mismo contrato, cómo se encontró y una frase que lo explica."""
    por_id = {fila.id_contrato: fila for fila in maestro}
    id_documento = contrato.id_contrato.valor
    if id_documento is not None and id_documento in por_id:
        return por_id[id_documento], "id_contrato", "con el mismo número"

    del_cliente = _filas_del_cliente(contrato, maestro)
    for fila in del_cliente:
        if all(_igual(contrato, fila, c) for c in CAMPOS_DE_DUPLICADO):
            return fila, "nit_valor_fechas", "con el mismo NIT, valor y fechas"

    objeto = contrato.objeto.valor if contrato.objeto else None
    if objeto is not None:
        parecidas = [(similitud(objeto, fila.objeto), fila) for fila in del_cliente]
        mejor = max(parecidas, key=lambda par: par[0], default=None)
        if mejor is not None and mejor[0] >= reglas.similitud_objeto:
            return mejor[1], "nit_objeto", f"con el mismo NIT y un objeto parecido ({mejor[0]:.2f})"
    return None


def _filas_del_cliente(
    contrato: ContratoExtraido, maestro: Sequence[FilaMaestro]
) -> list[FilaMaestro]:
    """Las filas del maestro con el mismo NIT del cliente (D7: primero por NIT)."""
    nit = _valor(contrato, "nit_cliente")
    return [fila for fila in maestro if nit is not None and fila.nit_cliente == nit]


def _nuevo(
    contrato: ContratoExtraido, maestro: Sequence[FilaMaestro], reglas: Reglas
) -> Validacion:
    """No coincide con nada (RN3). Si el cliente ya tiene contratos, se avisa: podría ser
    el mismo contrato escrito de otra forma, y eso lo decide una persona."""
    avisos = list(contrato.avisos)
    otros = _filas_del_cliente(contrato, maestro)
    if otros:
        ids = ", ".join(fila.id_contrato for fila in otros)
        avisos.append(
            f"el cliente ya tiene en el maestro: {ids}. Revise que no sea el mismo contrato"
        )
    return Validacion(
        mensaje_id=contrato.mensaje_id,
        clasificacion="nuevo",
        motivo=f"el {contrato.id_contrato.valor} no está en el maestro (RN3)",
        id_contrato=contrato.id_contrato.valor,
        requiere_revision=_dudosos(contrato, reglas),
        avisos=avisos,
    )


# --- Comparar campo por campo --------------------------------------------------------
def _campo(contrato: ContratoExtraido, nombre: str) -> CampoExtraido[object] | None:
    """El campo de la extracción, o None si el documento no lo trata (otrosí)."""
    valor = getattr(contrato, nombre)
    return valor if isinstance(valor, CampoExtraido) else None


def _valor(contrato: ContratoExtraido, nombre: str) -> object | None:
    campo = _campo(contrato, nombre)
    return campo.valor if campo is not None else None


def _igual(contrato: ContratoExtraido, fila: FilaMaestro, nombre: str) -> bool:
    """¿El documento dice lo mismo que el maestro? Un dato que no se encontró no es igual
    a nada (no se puede afirmar que coincide). Decimal compara el número: 120000.00 = 120000."""
    nuevo = _valor(contrato, nombre)
    return nuevo is not None and nuevo == getattr(fila, nombre)


def _diferencias(contrato: ContratoExtraido, fila: FilaMaestro) -> list[Diferencia]:
    """Los campos que el documento trae con un valor distinto al del maestro. Un campo que
    el documento no trata, o que no se encontró, no es una diferencia: no se toca."""
    diferencias = []
    for nombre in CAMPOS_COMPARADOS:
        nuevo = _valor(contrato, nombre)
        anterior = getattr(fila, nombre)
        if nuevo is not None and nuevo != anterior:
            diferencias.append(
                Diferencia(campo=nombre, antes=texto_csv(anterior), ahora=texto_csv(nuevo))
            )
    return diferencias


def _conflictos(
    contrato: ContratoExtraido, fila: FilaMaestro, coincidencia: Coincidencia
) -> list[Revision]:
    """Datos que no deberían cambiar nunca en un mismo contrato (RN5).

    Si la analista ya confirmó el campo (método confirmado_por_persona), el conflicto deja
    de bloquear: ella lo revisó y decidió seguir (decisión del Paso 8). El maestro no
    cambia por eso: el NIT y el país no están en CAMPOS_COMPARADOS."""
    conflictos = []
    # Un acta de inicio no trata las partes (D145): no hay NIT ni país que revisar.
    campo_nit, campo_pais = _campo(contrato, "nit_cliente"), _campo(contrato, "pais")
    nit = campo_nit.valor if campo_nit else None
    nit_confirmado = campo_nit is not None and campo_nit.metodo == "confirmado_por_persona"
    pais_confirmado = campo_pais is not None and campo_pais.metodo == "confirmado_por_persona"
    if nit is not None and nit != fila.nit_cliente and not nit_confirmado:
        conflictos.append(
            Revision(
                campo="nit_cliente",
                motivo=f"el documento dice {nit}, pero en el maestro el {fila.id_contrato} "
                f"es del NIT {fila.nit_cliente}",
            )
        )
    pais = campo_pais.valor if campo_pais else None
    if pais is not None and pais != fila.pais and not pais_confirmado:
        conflictos.append(
            Revision(
                campo="pais",
                motivo=f"el documento indica {pais}, pero en el maestro es {fila.pais}",
            )
        )
    # Se encontró por NIT (no por número) y el documento sí trae un número, distinto.
    # Un número confirmado ya no tiene el método "encabezado", así que deja de salir aquí.
    if coincidencia != "id_contrato" and contrato.id_contrato.metodo == "encabezado":
        conflictos.append(
            Revision(
                campo="id_contrato",
                motivo=f"el documento dice {contrato.id_contrato.valor}, pero parece ser el "
                f"{fila.id_contrato} del maestro",
            )
        )
    return conflictos


def _dudosos(contrato: ContratoExtraido, reglas: Reglas) -> list[Revision]:
    """Los campos con confianza menor al umbral (RN5), con la nota de la extracción."""
    revisiones = []
    for nombre in contrato.campos_baja_confianza(reglas.umbral_revision):
        campo = getattr(contrato, nombre)
        assert isinstance(campo, CampoBase)  # campos_baja_confianza solo devuelve campos
        explicacion = campo.nota or f"se encontró con el método {campo.metodo}"
        revisiones.append(
            Revision(campo=nombre, motivo=f"{explicacion} (confianza {campo.confianza})")
        )
    return revisiones


def _avisos_de_poliza(
    contrato: ContratoExtraido, fila: FilaMaestro, diferencias: list[Diferencia]
) -> list[str]:
    """RN9: si se amplía el plazo de un contrato con póliza, hay que ampliar la póliza."""
    fin = _valor(contrato, "fecha_fin")
    nuevo_fin = fin if isinstance(fin, date) else None
    cambia_fin = any(d.campo == "fecha_fin" for d in diferencias)
    if cambia_fin and amplia_plazo_con_poliza(fila, nuevo_fin):
        return [
            "se amplía el plazo de un contrato con póliza: al registrar, el estado de la "
            "póliza quedará pendiente hasta que se amplíe su vigencia (RN9)"
        ]
    return []


def amplia_plazo_con_poliza(fila: FilaMaestro, nuevo_fin: date | None) -> bool:
    """¿La nueva fecha de fin alarga un contrato que tiene póliza? (RN9)
    La usan el aviso de aquí y el registro (Paso 8), que deja la póliza pendiente."""
    return fila.requiere_poliza and nuevo_fin is not None and nuevo_fin > fila.fecha_fin

