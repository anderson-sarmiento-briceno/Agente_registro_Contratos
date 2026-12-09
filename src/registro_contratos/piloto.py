"""El piloto (Paso 22): un lote de mensajes nuevos y desordenados, medido contra O1 a O4.

Qué hay en la carpeta piloto/ del proyecto:
    piloto/buzon/msg-101 … msg-108   los mensajes (mismo formato que datos/buzon/)
    piloto/esperado.yaml             lo que DEBE pasar con cada uno, según las reglas del
                                     plan; se escribió ANTES de correr el lote

Cómo se usa:
    1. `preparar_raiz` arma una raíz de trabajo (dentro de out/) con config/, el maestro y
       los comerciales de datos/ y el buzón del piloto en lugar del de ejemplo. Ni datos/
       ni piloto/ se tocan: el agente trabaja sobre esa copia, igual que en las pruebas.
    2. Se procesa el lote: sin modelo, con `procesar_buzon` de la demostración (lo hace
       scripts/piloto.py), o con el modelo real en el chat (`scripts/chat.py --piloto`).
    3. `medir` compara lo que quedó con lo esperado y calcula O1 a O4 (sección 4 del plan):
       O1  clasificaciones correctas: clasificación y acción iguales a las esperadas;
       O2  maestro sano: ningún id_contrato repetido y cada actualización en el historial;
       O3  nada dudoso sin la persona: ningún mensaje registrado con campos en revisión
           y ninguna columna con un valor prohibido (`no_debe`, por ejemplo país CO para
           un contrato de México);
       O4  alertas completas: las del reporte son exactamente las que salen de contar
           a mano en el maestro final (vencen en ≤ N días y pólizas pendientes).
    4. `reporte_md` arma la tabla para SOLUCION.md (B13) y la terminal.

Sin confirmaciones de la analista: el piloto mide la primera pasada. Lo que queda en
revisión debe quedar SIN registrar (O3); es la analista quien decide después.
"""

import json
import shutil
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.demostracion import ResultadoDemo
from registro_contratos.dominio.lectura import ARCHIVO_COMERCIALES, ARCHIVO_MAESTRO, CARPETA_DATOS
from registro_contratos.dominio.maestro import ARCHIVO_HISTORIAL
from registro_contratos.dominio.modelos import FilaMaestro
from registro_contratos.herramientas.contexto import Contexto
from registro_contratos.herramientas.contratos import CARPETA_SHAREPOINT, maestro_vigente

CARPETA_PILOTO = "piloto"
ARCHIVO_ESPERADO = "esperado.yaml"
# Dónde trabaja el piloto: out/piloto/ (out/ está en .gitignore y se puede borrar).
CARPETA_TRABAJO = "piloto"

Clasificacion = Literal["nuevo", "actualizacion", "duplicado", "rechazado"]
# "sin_registrar": queda esperando a la analista, con campos en revisión.
Accion = Literal["insertar", "actualizar", "sin_cambios", "rechazar", "sin_registrar"]


# --- Lo esperado ---------------------------------------------------------------------
class Resultado(BaseModel):
    """Una clasificación y una acción, y (si importa) qué debe decir el motivo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clasificacion: Clasificacion
    accion: Accion
    motivo_contiene: str | None = None  # sin importar mayúsculas


class MensajeEsperado(Resultado):
    """Lo que debe pasar con un mensaje (piloto/esperado.yaml)."""

    id_contrato: str | None = None
    fila: dict[str, str] = {}  # columnas del maestro que deben quedar así
    no_debe: dict[str, str] = {}  # columnas que NUNCA deben quedar con ese valor
    # Otro resultado que también es correcto (por ejemplo, rechazar con un motivo claro en
    # vez de dejarlo en revisión). Se escribe junto con el principal, no después.
    o_bien: Resultado | None = None
    por_que: str


class Esperado(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    hoy: date
    mensajes: dict[str, MensajeEsperado]


def cargar_esperado(raiz: Path = RAIZ_PROYECTO) -> Esperado:
    """Lee piloto/esperado.yaml. Si está mal escrito, pydantic dice qué y dónde."""
    texto = (raiz / CARPETA_PILOTO / ARCHIVO_ESPERADO).read_text(encoding="utf-8")
    return Esperado.model_validate(yaml.safe_load(texto))


# --- La raíz de trabajo --------------------------------------------------------------
def preparar_raiz(destino: Path, raiz: Path = RAIZ_PROYECTO) -> Path:
    """Arma (desde cero) una raíz de trabajo en `destino`: config/ y el maestro y los
    comerciales de datos/, con el buzón del piloto. Lo que hubiera en `destino` se borra,
    así cada corrida empieza con el maestro original (RN6). Devuelve `destino`."""
    if destino.exists():
        shutil.rmtree(destino)
    datos = destino / CARPETA_DATOS
    datos.mkdir(parents=True)
    shutil.copytree(raiz / "config", destino / "config")
    shutil.copy2(raiz / CARPETA_DATOS / ARCHIVO_MAESTRO, datos / ARCHIVO_MAESTRO)
    shutil.copy2(raiz / CARPETA_DATOS / ARCHIVO_COMERCIALES, datos / ARCHIVO_COMERCIALES)
    shutil.copytree(raiz / CARPETA_PILOTO / "buzon", datos / "buzon")
    return destino


# --- La medición ---------------------------------------------------------------------
@dataclass
class FilaMedida:
    """Un mensaje del piloto: lo que pasó frente a lo esperado."""

    mensaje_id: str
    esperado: MensajeEsperado
    clasificacion: str
    accion: str
    id_contrato: str | None
    en_revision: list[str]
    motivo: str = ""
    # Columnas que no quedaron como se esperaba: "valor: 190000.00 (se esperaba 190000)".
    columnas_mal: list[str] = field(default_factory=list)
    prohibidas: list[str] = field(default_factory=list)  # valores de `no_debe` que aparecieron

    def _coincide(self, esperado: Resultado) -> bool:
        motivo_ok = esperado.motivo_contiene is None or (
            esperado.motivo_contiene.lower() in self.motivo.lower()
        )
        return (
            self.clasificacion == esperado.clasificacion
            and self.accion == esperado.accion
            and motivo_ok
        )

    @property
    def correcto(self) -> bool:
        """O1: la clasificación, la acción y el motivo son los esperados (o los de la
        alternativa `o_bien`), y la fila quedó bien."""
        alternativa = self.esperado.o_bien
        resultado_ok = self._coincide(self.esperado) or (
            alternativa is not None and self._coincide(alternativa)
        )
        return resultado_ok and not self.columnas_mal

    @property
    def registro_dudoso(self) -> bool:
        """O3: se escribió en el maestro con campos en revisión, o con un valor prohibido."""
        escribio = self.accion in ("insertar", "actualizar")
        return (escribio and bool(self.en_revision)) or bool(self.prohibidas)


@dataclass
class Medicion:
    filas: list[FilaMedida]
    repetidos: list[str]  # id_contrato que aparece más de una vez en el maestro final
    actualizaciones_sin_historial: list[str]
    alertas_faltan: list[str]  # en el maestro final, pero no en el reporte
    alertas_sobran: list[str]  # en el reporte, pero no en el maestro final
    inesperados: list[str]  # errores de herramientas que no debían pasar

    @property
    def correctos(self) -> int:
        return sum(1 for f in self.filas if f.correcto)

    @property
    def dudosos(self) -> int:
        return sum(1 for f in self.filas if f.registro_dudoso)

    @property
    def o1(self) -> bool:
        return self.correctos == len(self.filas)

    @property
    def o2(self) -> bool:
        return not self.repetidos and not self.actualizaciones_sin_historial

    @property
    def o3(self) -> bool:
        return self.dudosos == 0

    @property
    def o4(self) -> bool:
        return not self.alertas_faltan and not self.alertas_sobran


def medir(ctx: Contexto, resultado: ResultadoDemo, esperado: Esperado) -> Medicion:
    """Compara el lote procesado (en `ctx`) con lo esperado. No escribe nada."""
    maestro = maestro_vigente(ctx)
    por_id = {f.id_contrato: f for f in maestro}
    filas: list[FilaMedida] = []
    for fila in resultado.filas:
        if fila.mensaje_id not in esperado.mensajes:
            continue  # un mensaje sin respuesta esperada no se mide
        espera = esperado.mensajes[fila.mensaje_id]
        medida = FilaMedida(
            mensaje_id=fila.mensaje_id,
            esperado=espera,
            clasificacion=fila.clasificacion,
            accion=_accion(fila.accion),
            id_contrato=fila.id_contrato,
            en_revision=fila.en_revision,
            motivo=fila.motivo,
        )
        id_buscado = espera.id_contrato or fila.id_contrato
        en_maestro = por_id.get(id_buscado) if id_buscado else None
        medida.columnas_mal = _columnas_mal(espera.fila, en_maestro)
        # `no_debe` se busca en la fila del mensaje, si llegó a escribirse.
        escrita = por_id.get(fila.id_contrato) if fila.id_contrato else None
        medida.prohibidas = _prohibidas(espera.no_debe, escrita)
        filas.append(medida)

    faltan, sobran = _alertas(ctx, maestro, resultado)
    return Medicion(
        filas=filas,
        repetidos=_repetidos(maestro),
        actualizaciones_sin_historial=_sin_historial(ctx, filas),
        alertas_faltan=faltan,
        alertas_sobran=sobran,
        inesperados=list(resultado.inesperados),
    )


def _accion(accion: str) -> str:
    """La demostración dice "sin registrar"; lo esperado, "sin_registrar"."""
    return "sin_registrar" if accion == "sin registrar" else accion


def _columnas_mal(fila_esperada: dict[str, str], fila: FilaMaestro | None) -> list[str]:
    if not fila_esperada:
        return []
    if fila is None:
        return ["la fila no está en el maestro"]
    csv = fila.a_csv()
    return [
        f"{columna}: «{csv.get(columna, '')}» (se esperaba «{valor}»)"
        for columna, valor in fila_esperada.items()
        if not _iguales(csv.get(columna, ""), valor)
    ]


def _iguales(actual: str, esperado: str) -> bool:
    """Iguales como texto, o como número ("190000.00" es lo mismo que "190000")."""
    if actual == esperado:
        return True
    try:
        return Decimal(actual) == Decimal(esperado)
    except InvalidOperation:
        return False


def _prohibidas(no_debe: dict[str, str], fila: FilaMaestro | None) -> list[str]:
    if fila is None:
        return []
    csv = fila.a_csv()
    return [f"{c}: «{v}»" for c, v in no_debe.items() if csv.get(c) == v]


def _repetidos(maestro: list[FilaMaestro]) -> list[str]:
    vistos: set[str] = set()
    repetidos: list[str] = []
    for fila in maestro:
        if fila.id_contrato in vistos:
            repetidos.append(fila.id_contrato)
        vistos.add(fila.id_contrato)
    return repetidos


def _sin_historial(ctx: Contexto, filas: list[FilaMedida]) -> list[str]:
    """Mensajes que actualizaron el maestro sin dejar su línea en historial.jsonl (O2)."""
    ruta = ctx.ruta_out(CARPETA_SHAREPOINT, ARCHIVO_HISTORIAL)
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    con_historial = {
        str(json.loads(linea).get("mensaje_id"))
        for linea in lineas
        if linea.strip() and json.loads(linea).get("accion") == "actualizar"
    }
    return [
        f.mensaje_id
        for f in filas
        if f.accion == "actualizar" and f.mensaje_id not in con_historial
    ]


def _alertas(
    ctx: Contexto, maestro: list[FilaMaestro], resultado: ResultadoDemo
) -> tuple[list[str], list[str]]:
    """O4: lo que el reporte debía traer, contado a mano en el maestro final, frente a lo
    que trajo. Se revisan las dos secciones del objetivo: vencen pronto y pólizas
    pendientes. Devuelve (faltan, sobran), cada una como "sección: id"."""
    dias = ctx.reglas().dias_alerta_vencimiento
    limite = ctx.hoy + timedelta(days=dias)
    deben = {
        "vencen": {f.id_contrato for f in maestro if ctx.hoy <= f.fecha_fin <= limite},
        "polizas_pendientes": {f.id_contrato for f in maestro if f.estado_poliza == "pendiente"},
    }
    # contratos_alertas devuelve {"alertas": {...secciones...}, "reporte": ...}.
    envoltura = resultado.alertas or {}
    datos = envoltura.get("alertas")
    if not isinstance(datos, dict):
        datos = {}
    faltan: list[str] = []
    sobran: list[str] = []
    for seccion, ids in deben.items():
        lista = datos.get(seccion)
        trae = {
            str(c.get("id_contrato"))
            for c in (lista if isinstance(lista, list) else [])
            if isinstance(c, dict)
        }
        faltan += [f"{seccion}: {i}" for i in sorted(ids - trae)]
        sobran += [f"{seccion}: {i}" for i in sorted(trae - ids)]
    return faltan, sobran


# --- El reporte ----------------------------------------------------------------------
def _marca(ok: bool) -> str:
    return "✅" if ok else "❌"


def reporte_md(medicion: Medicion) -> str:
    """La tabla de resultados del piloto, en Markdown."""
    total = len(medicion.filas)
    lineas = [
        "| Mensaje | Esperado | Resultado | Revisión | ¿Bien? | Detalle |",
        "|---|---|---|---|---|---|",
    ]
    for f in medicion.filas:
        detalle = "; ".join(f.columnas_mal + [f"prohibido: {p}" for p in f.prohibidas])
        if not f.correcto and f.motivo:
            detalle = "; ".join(x for x in (detalle, f"motivo: «{f.motivo}»") if x)
        detalle = detalle.replace("|", "/") or "—"  # una "|" rompería la tabla
        lineas.append(
            f"| {f.mensaje_id} | {f.esperado.clasificacion} → {f.esperado.accion} "
            f"| {f.clasificacion} → {f.accion}"
            f"{' ' + f.id_contrato if f.id_contrato else ''} "
            f"| {', '.join(f.en_revision) or '—'} | {_marca(f.correcto)} | {detalle} |"
        )
    lineas += [
        "",
        "| Objetivo | Meta | Resultado |",
        "|---|---|---|",
        f"| O1 Clasificaciones correctas | {total} de {total} "
        f"| {_marca(medicion.o1)} {medicion.correctos} de {total} |",
        f"| O2 Maestro sano | 0 repetidos; cada actualización en el historial "
        f"| {_marca(medicion.o2)} repetidos: {', '.join(medicion.repetidos) or 'ninguno'}; "
        f"sin historial: {', '.join(medicion.actualizaciones_sin_historial) or 'ninguno'} |",
        f"| O3 Nada dudoso sin la analista | 0 | {_marca(medicion.o3)} {medicion.dudosos} |",
        f"| O4 Alertas completas | 100 % "
        f"| {_marca(medicion.o4)} faltan: {', '.join(medicion.alertas_faltan) or 'ninguna'}; "
        f"sobran: {', '.join(medicion.alertas_sobran) or 'ninguna'} |",
    ]
    if medicion.inesperados:
        lineas += ["", "Errores inesperados: " + "; ".join(medicion.inesperados)]
    return "\n".join(lineas) + "\n"
