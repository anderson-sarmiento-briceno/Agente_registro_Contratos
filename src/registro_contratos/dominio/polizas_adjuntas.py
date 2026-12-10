"""La póliza que llega adjunta al contrato, en el mismo correo (piloto, Paso 22, D144).

En el piloto, msg-107 traía el contrato y su póliza de cumplimiento, y el contrato quedó con
la póliza «pendiente»: la alerta de pólizas mostraba un falso pendiente. Aquí se lee la
póliza y se dice si cubre lo que exige el contrato. NO se cambia nada por su cuenta: la
analista decide con el botón Aprobar (principio 3), confirmando `estado_poliza`.

De la póliza se leen cuatro datos, sobre el texto normalizado:
- que ES una póliza: una de las primeras líneas empieza con "PÓLIZA";
- su número: "PÓLIZA … No. 45-44-101012345";
- qué contrato ampara: "… contrato … No. CT-2026-021";
- los tipos (cumplimiento, calidad…), con las palabras de reglas.yaml, en el título y en
  las líneas de "amparo";
- hasta cuándo es vigente: la fecha después de "HASTA" en la línea de "VIGENCIA".

Cubre si, para CADA tipo que exige el contrato, hay una póliza del mismo contrato con ese
tipo y vigente al menos hasta el fin del contrato.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from registro_contratos.dominio.documentos import LINEAS_DE_ENCABEZADO, PATRON_POLIZA
from registro_contratos.dominio.extraccion.fechas import FechaInvalida, fechas_en
from registro_contratos.dominio.lectura import leer_adjunto
from registro_contratos.dominio.modelos import Correo, FilaMaestro, TipoPoliza
from registro_contratos.dominio.reglas import Reglas, tipos_poliza_en_texto
from registro_contratos.dominio.texto import normalizar

# El título "PÓLIZA DE SEGURO…" se busca solo al principio, con el mismo patrón con que
# documentos.py dice que el adjunto es una póliza (así los dos deciden igual).
PATRON_TITULO = PATRON_POLIZA
# El mismo formato de número que usan los contratos: "No. CT-2026-021", "NRO. 45-44-1012".
_NUMERO = r"(?:NO\.?|NRO\.?|N°|NUMERO)\s*(?P<codigo>[A-Z0-9]+(?:-[A-Z0-9]+)+)"
PATRON_NUMERO_POLIZA = re.compile(rf"^POLIZA\b[^\n]*?\b{_NUMERO}")
# El contrato amparado: la palabra CONTRATO y, en la misma línea, su número.
PATRON_CONTRATO = re.compile(rf"\bCONTRATO\b[^\n]{{0,80}}?\b{_NUMERO}")
PATRON_AMPARO = re.compile(r"\bAMPAR")
PATRON_VIGENCIA = re.compile(r"\bVIGENCIA\b")
PATRON_HASTA = re.compile(r"\bHASTA\b")


@dataclass(frozen=True)
class PolizaAdjunta:
    """Lo que se leyó de una póliza. Un dato que no se encontró queda en None (principio 2)."""

    adjunto: str
    numero: str | None
    contrato: str | None  # el número del contrato que ampara
    tipos: list[TipoPoliza]
    vigente_hasta: date | None


@dataclass(frozen=True)
class Cobertura:
    """Si las pólizas adjuntas cubren lo que exige el contrato, y por qué, en palabras simples."""

    cubre: bool
    explicacion: str
    adjuntos: list[str]  # las pólizas que sirvieron (para archivarlas al confirmar)


def es_poliza(texto: str) -> bool:
    """True si una de las primeras líneas empieza con "PÓLIZA"."""
    lineas = [linea.strip() for linea in normalizar(texto).splitlines() if linea.strip()]
    return any(PATRON_TITULO.match(linea) for linea in lineas[:LINEAS_DE_ENCABEZADO])


def leer_poliza(adjunto: str, texto: str, reglas: Reglas) -> PolizaAdjunta | None:
    """Los datos de la póliza, o None si el texto no es una póliza."""
    if not es_poliza(texto):
        return None
    lineas = [linea.strip() for linea in normalizar(texto).splitlines() if linea.strip()]
    titulo = next(linea for linea in lineas if PATRON_TITULO.match(linea))
    numero = PATRON_NUMERO_POLIZA.search(titulo)
    contrato = next(
        (c.group("codigo") for linea in lineas if (c := PATRON_CONTRATO.search(linea))), None
    )
    amparos = " ".join([titulo, *(linea for linea in lineas if PATRON_AMPARO.search(linea))])
    return PolizaAdjunta(
        adjunto=adjunto,
        numero=numero.group("codigo") if numero else None,
        contrato=contrato,
        tipos=tipos_poliza_en_texto(reglas, amparos),
        vigente_hasta=_vigente_hasta(lineas),
    )


def polizas_del_mensaje(raiz: Path, correo: Correo, reglas: Reglas) -> list[PolizaAdjunta]:
    """Las pólizas adjuntas al correo, en el orden de los adjuntos. Un adjunto que no se
    puede leer, o que no es una póliza, simplemente no está en la lista."""
    polizas = []
    for nombre in correo.adjuntos:
        lectura = leer_adjunto(raiz, correo.id, nombre)
        if lectura.datos:
            poliza = leer_poliza(nombre, lectura.datos[0], reglas)
            if poliza is not None:
                polizas.append(poliza)
    return polizas


def evaluar_cobertura(polizas: Sequence[PolizaAdjunta], fila: FilaMaestro) -> Cobertura | None:
    """¿Las pólizas adjuntas cubren lo que exige esta fila del maestro?
    None si no hay nada que decir: no llegó póliza, el contrato no exige póliza o ya está
    vigente."""
    if not polizas or not fila.requiere_poliza or fila.estado_poliza == "vigente":
        return None
    del_contrato = [p for p in polizas if p.contrato == fila.id_contrato]
    if not del_contrato:
        nombres = ", ".join(p.adjunto for p in polizas)
        return Cobertura(
            False, f"la póliza adjunta ({nombres}) no dice que ampare el {fila.id_contrato}", []
        )

    faltan: list[str] = []
    usadas: list[PolizaAdjunta] = []
    for tipo in fila.tipo_poliza:
        con_tipo = [p for p in del_contrato if tipo in p.tipos]
        vigentes = [p for p in con_tipo if p.vigente_hasta and p.vigente_hasta >= fila.fecha_fin]
        if vigentes:
            usadas.append(vigentes[0])
        elif con_tipo:
            hasta = con_tipo[0].vigente_hasta
            cuando = f"vence el {hasta.isoformat()}" if hasta else "no dice hasta cuándo es vigente"
            faltan.append(f"la de {tipo} {cuando} y el contrato termina el {fila.fecha_fin}")
        else:
            faltan.append(f"no llegó la de {tipo}")

    if faltan:
        return Cobertura(False, "la póliza adjunta no cubre todo: " + "; ".join(faltan), [])
    # Una misma póliza puede amparar varios tipos: se nombra una sola vez.
    unicas = list({p.adjunto: p for p in usadas}.values())
    descripcion = "; ".join(_describir(p) for p in unicas)
    return Cobertura(
        True,
        f"{descripcion}: cubre lo que exige el {fila.id_contrato}",
        [p.adjunto for p in unicas],
    )


def _describir(poliza: PolizaAdjunta) -> str:
    """«la póliza 45-44-101012345 (poliza.txt) ampara cumplimiento hasta 2027-12-31»"""
    numero = f" {poliza.numero}" if poliza.numero else ""
    tipos = ", ".join(poliza.tipos) or "sin tipo"
    hasta = poliza.vigente_hasta.isoformat() if poliza.vigente_hasta else "sin fecha"
    return f"la póliza{numero} ({poliza.adjunto}) ampara {tipos} hasta {hasta}"


def _vigente_hasta(lineas: Sequence[str]) -> date | None:
    """La fecha después de "HASTA" en la línea de "VIGENCIA"; si no dice "hasta", la última
    fecha de esa línea. Una fecha que no existe se toma como no encontrada."""
    for linea in lineas:
        if not PATRON_VIGENCIA.search(linea):
            continue
        try:
            fechas = fechas_en(linea)
        except FechaInvalida:
            return None
        hasta = PATRON_HASTA.search(linea)
        despues = [f for f in fechas if hasta and f.posicion > hasta.start()]
        if despues:
            return despues[0].fecha
        if fechas:
            return fechas[-1].fecha
    return None
