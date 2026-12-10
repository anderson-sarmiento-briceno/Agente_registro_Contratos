"""El acuse para el comercial (regla de gobierno, punto 3; ajuste 4 de B13, Paso 22).

La regla dice que el comercial recibe, en menos de una hora hábil: que se recibió su correo,
cómo se clasificó, con qué número quedó y qué falta. Enviarlo necesita la integración con el
correo (sección 14 del plan, fase posterior). Mientras tanto, este módulo deja el TEXTO listo,
un archivo por mensaje en out/acuses/<mensaje>.txt, para que la analista lo copie o para que
la integración solo tenga que enviarlo.

No usa el modelo ni inventa nada: lee el buzón, out/procesados.json y la copia del maestro.
"""

from dataclasses import dataclass
from pathlib import Path

from registro_contratos.dominio.archivos import escribir_texto_seguro
from registro_contratos.dominio.buzon import revisar_mensaje
from registro_contratos.dominio.lectura import (
    ARCHIVO_MAESTRO,
    leer_buzon,
    leer_comerciales,
    leer_maestro,
)
from registro_contratos.dominio.modelos import Correo, FilaMaestro
from registro_contratos.dominio.procesados import (
    ARCHIVO_PROCESADOS,
    MensajeProcesado,
    leer_procesados,
)
from registro_contratos.dominio.reglas import Reglas

CARPETA_ACUSES = "acuses"
DIAS_PARA_REVISAR = 2  # regla de gobierno, punto 3: lo que queda en revisión, en 2 días hábiles
NOTA_FINAL = (
    "Este acuse lo preparó el registro de contratos. Todavía no se envía solo: falta la "
    "integración con el correo."
)


@dataclass(frozen=True)
class Acuse:
    mensaje_id: str
    para: str
    texto: str


def acuse_de(
    correo: Correo,
    procesado: MensajeProcesado | None,
    fila: FilaMaestro | None,
    motivo_rechazo: str,
    comercial: str | None,
) -> Acuse:
    """El texto del acuse de un mensaje. `motivo_rechazo` solo se usa si se rechazó."""
    saludo = f"Hola, {comercial.split()[0]}:" if comercial else "Hola:"
    asunto = correo.asunto.strip() or "(sin asunto)"
    lineas = [
        f"Para: {correo.de}",
        f"Asunto: Re: {asunto} · recibido",
        "",
        saludo,
        "",
        f"Recibimos su correo del {correo.fecha.date().isoformat()}.",
        _que_paso(procesado, motivo_rechazo),
    ]
    if fila is not None and fila.estado_poliza == "pendiente":
        tipos = ", ".join(t.replace("_", " ") for t in fila.tipo_poliza)
        lineas.append(
            f"La póliza del {fila.id_contrato} está pendiente ({tipos}): envíela, o su "
            "ampliación, al buzón de contratos cuando la tenga."
        )
    lineas += ["", NOTA_FINAL, ""]
    return Acuse(correo.id, correo.de, "\n".join(lineas))


def _que_paso(procesado: MensajeProcesado | None, motivo_rechazo: str) -> str:
    if procesado is None:
        return (
            "Está en revisión: la analista confirma algunos datos y lo resuelve en "
            f"{DIAS_PARA_REVISAR} días hábiles."
        )
    numero = procesado.id_contrato
    if procesado.clasificacion == "nuevo":
        return f"Quedó registrado en el maestro de contratos como {numero}."
    if procesado.clasificacion == "actualizacion":
        return f"Se actualizó el contrato {numero} en el maestro."
    if procesado.clasificacion == "duplicado":
        return f"Ya estaba en el maestro como {numero}: no hubo cambios."
    return f"No se registró: {procesado.motivo or motivo_rechazo}."


def _para_el_comercial(correo: Correo, motivo: str) -> str:
    """El motivo del rechazo sin detalles internos: sin el nombre del adjunto al comienzo
    ("contrato.txt: …") y sin nombrar archivos de configuración."""
    for adjunto in correo.adjuntos:
        motivo = motivo.replace(f"{adjunto}: ", "")
    return motivo.replace(
        "que no está configurado en reglas.yaml (sección paises)",
        "con el que el registro todavía no trabaja; la analista le escribirá",
    )


def generar_acuses(raiz: Path, carpeta_out: Path, reglas: Reglas) -> list[Acuse]:
    """Arma el acuse de cada mensaje del buzón (procesado o no) y lo escribe en
    <carpeta_out>/acuses/<mensaje>.txt. Devuelve los acuses, en el orden del buzón."""
    procesados = dict(leer_procesados(carpeta_out / ARCHIVO_PROCESADOS).datos)
    copia = carpeta_out / "sharepoint" / ARCHIVO_MAESTRO
    filas = leer_maestro(raiz, copia if copia.exists() else None).datos
    maestro = {f.id_contrato: f for f in filas}
    comerciales = {c.email.lower(): c for c in leer_comerciales(raiz).datos}

    acuses = []
    for correo in leer_buzon(raiz).datos:
        procesado = procesados.get(correo.id)
        fila = maestro.get(procesado.id_contrato or "") if procesado else None
        # El motivo de un rechazo se vuelve a leer del contenido: no se guarda en
        # procesados.json (salvo al descartar, D143).
        revisado, _ = revisar_mensaje(raiz, correo, comerciales, reglas.siglas_identificador)
        motivo = (
            _para_el_comercial(correo, revisado.motivo)
            if revisado.tipo_documento == "ninguno"
            else "no se pudo asociar a un contrato del maestro; la analista le escribirá"
        )
        comercial = comerciales.get(correo.de.lower())
        acuse = acuse_de(correo, procesado, fila, motivo, comercial.nombre if comercial else None)
        escribir_texto_seguro(carpeta_out / CARPETA_ACUSES / f"{correo.id}.txt", acuse.texto)
        acuses.append(acuse)
    return acuses
