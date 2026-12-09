"""Chat con el agente en la terminal (Pasos 13 y 14). Usa el modelo REAL: necesita la
clave en .env y gasta dinero en cada mensaje (el buzón completo, menos de un centavo).

Después de cada respuesta muestra:
  - la tabla de herramientas del turno, en orden, con ✓ (bien), ✗ (falló), ⏸ (espera
    aprobación), ⊘ (rechazada), ⊗ (cancelada) u ○ (no se ejecutó) y la frase del log;
    con ⚠ si el resultado traía texto que parece una orden (Paso 15);
  - la respuesta del agente, y debajo los avisos de los guardarraíles (datos ocultos);
  - los tokens y el costo aproximado del turno y de toda la sesión.

Tarjetas de aprobación (Paso 14, D82): si el agente pidió confirmar un campo, el chat
muestra la tarjeta ("Se escribirá «…» en …") y pregunta APARTE, fuera de la conversación:
«a» aprueba, «r» rechaza y Enter la deja abierta. Es el equivalente del botón de la web.
Escribir "sí" en el chat no aprueba nada: un mensaje nuevo cancela las tarjetas abiertas.

Uso:  uv run python scripts/chat.py
      uv run python scripts/chat.py --hoy 2026-09-03 --salida out/prueba --usuario laura
      uv run python scripts/chat.py --piloto     # el lote del piloto (Paso 22), desde cero
Para terminar, escriba «salir» (o Ctrl+Z y Enter en Windows).
"""

import argparse
import io
import json
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path

from pydantic import ValidationError

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.ciclo import Agente, LlamadaRealizada, Topes, Turno
from registro_contratos.agente.instrucciones import InstruccionesInvalidas, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM
from registro_contratos.agente.llm.costos import texto_costo
from registro_contratos.agente.llm.proveedor_anthropic import ProveedorAnthropic
from registro_contratos.agente.llm.tipos import ErrorLLM
from registro_contratos.agente.registro_costos import ARCHIVO_COSTOS, RegistroCostos
from registro_contratos.agente.sesion import Sesion
from registro_contratos.config import RAIZ_PROYECTO, Configuracion
from registro_contratos.dominio.reglas import ReglasInvalidas
from registro_contratos.dominio.validacion import describir_error_validacion
from registro_contratos.herramientas.contexto import CARPETA_SALIDA
from registro_contratos.piloto import CARPETA_TRABAJO, cargar_esperado, preparar_raiz

PALABRAS_PARA_SALIR = {"salir", "exit", "quit"}
MARCAS = {
    "ok": "✓",
    "error": "✗",
    "pendiente": "⏸",
    "rechazada": "⊘",
    "cancelada": "⊗",
    "no_ejecutada": "○",
}
# Las únicas respuestas que aprueban o rechazan una tarjeta. Cualquier otra (también "sí")
# la deja abierta: así nada se aprueba por error.
APROBAR = {"a", "aprobar"}
RECHAZAR = {"r", "rechazar"}
PREGUNTA_TARJETA = "  [a] Aprobar · [r] Rechazar · [Enter] dejarla abierta: "


def imprimir_llamadas(llamadas: list[LlamadaRealizada]) -> None:
    """La tabla de herramientas del turno, en el orden en que se llamaron."""
    if not llamadas:
        print("  (no usó herramientas)")
        return
    for numero, llamada in enumerate(llamadas, start=1):
        argumentos = json.dumps(dict(llamada.argumentos), ensure_ascii=False)
        print(f"  {numero:>2}. {MARCAS[llamada.estado]} {llamada.herramienta} {argumentos}")
        print(f"        {llamada.resumen}")
        if llamada.parece_orden:
            print("        ⚠ trae texto de un correo o documento que parece una orden")


def imprimir_turno(turno: Turno, sesion: Sesion, modelo: str) -> None:
    print("\nHerramientas de este turno:")
    imprimir_llamadas(turno.llamadas)
    print(f"\nAgente:\n{turno.texto}")
    for aviso in turno.avisos:  # los guardarraíles (Paso 15)
        print(f"\n{aviso}")
    print(
        f"\n[turno: {turno.uso.total} tokens, {texto_costo(modelo, turno.uso)} · "
        f"sesión: {sesion.uso.total} tokens, {texto_costo(modelo, sesion.uso)}]"
    )


def resolver_tarjetas(
    agente: Agente, sesion: Sesion, turno: Turno, leer: Callable[[str], str], modelo: str
) -> None:
    """El "botón" de la terminal (D82): una pregunta por tarjeta abierta, fuera del chat.
    Cada respuesta llama a agente.resolver; el modelo solo se llama al resolver la última."""
    while turno.pendientes:
        tarjeta = turno.pendientes[0]
        print(f"\n⏸ Confirmación {tarjeta.id} ({len(turno.pendientes)} abiertas)")
        print(f"  {tarjeta.tarjeta}")
        try:
            respuesta = leer(PREGUNTA_TARJETA).strip().lower()
        except EOFError:
            return
        if respuesta in APROBAR:
            turno = agente.resolver(sesion, tarjeta.id, aprobar=True)
        elif respuesta in RECHAZAR:
            turno = agente.resolver(sesion, tarjeta.id, aprobar=False)
        else:
            print(
                "  Quedan abiertas. Si escribe un mensaje nuevo, se cancelan sin ejecutarse."
            )
            return
        imprimir_turno(turno, sesion, modelo)


def _fecha(texto: str) -> date:
    try:
        return date.fromisoformat(texto)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"«{texto}» no es una fecha AAAA-MM-DD") from error


def carpeta_salida(raiz: Path, texto: str | None) -> Path:
    """La carpeta de trabajo: out/ o una carpeta dentro de out/ (nunca datos/ ni otra).
    Lanza ValueError si `texto` se sale de out/."""
    salida = (raiz / "out").resolve()
    if texto is None:
        return salida
    carpeta = (raiz / texto).resolve()
    if not carpeta.is_relative_to(salida):
        raise ValueError(f"«{texto}» no está dentro de out/")
    return carpeta


def main(
    argumentos: list[str] | None = None,
    adaptador: AdaptadorLLM | None = None,
    leer: Callable[[str], str] = input,
    raiz: Path = RAIZ_PROYECTO,
) -> int:
    """`adaptador`, `leer` y `raiz` solo los pasan las pruebas (un ModeloFalso, un guion de
    mensajes y una copia temporal del proyecto); si no se dan, se usa el modelo real, el
    teclado y el proyecto."""
    lector = argparse.ArgumentParser(description="Chat con el agente (modelo real).")
    lector.add_argument("--hoy", type=_fecha, default=None, help="fecha de la sesión AAAA-MM-DD")
    lector.add_argument(
        "--salida", default=None, help="carpeta de trabajo dentro de out/ (por defecto, out/)"
    )
    lector.add_argument(
        "--usuario",
        default="analista",
        help="quién trabaja: queda en cada confirmación (por defecto, analista)",
    )
    lector.add_argument(
        "--piloto",
        action="store_true",
        help="trabaja sobre el lote del piloto (piloto/buzon/) en out/piloto/chat/ (Paso 22)",
    )
    opciones = lector.parse_args(argumentos)
    proyecto = raiz  # out/costos.jsonl siempre va en el proyecto, aun con --piloto
    if opciones.piloto:
        if opciones.salida is not None:
            print("--piloto ya elige su carpeta (out/piloto/chat/): no use --salida con él.")
            return 1
        # Una raíz de trabajo nueva en cada sesión: el maestro original más el buzón del
        # piloto (Paso 22). La fecha por defecto es la del lote (piloto/esperado.yaml).
        esperado = cargar_esperado(raiz)
        raiz = preparar_raiz(raiz / CARPETA_SALIDA / CARPETA_TRABAJO / "chat", proyecto)
        opciones.hoy = opciones.hoy or esperado.hoy
    try:
        carpeta = carpeta_salida(raiz, opciones.salida)
    except ValueError as error:
        print(f"No se puede usar esa carpeta: {error}")
        return 1

    try:
        config = Configuracion()
        if adaptador is None:
            adaptador = ProveedorAnthropic.desde_configuracion(config)
        instrucciones = cargar_instrucciones()
    except ValidationError as error:
        print("Hay un valor no válido en el archivo .env:")
        for detalle in describir_error_validacion(error):
            print(f"  - {detalle}")
        return 1
    except (InstruccionesInvalidas, ReglasInvalidas) as error:
        print(f"No se pudieron armar las instrucciones del agente: {error}")
        return 1
    except ErrorLLM as error:
        print(f"No se puede iniciar el chat: {error.mensaje}")
        return 1

    topes = Topes.desde_configuracion(config)
    # El costo de cada turno, en out/costos.jsonl con origen "chat" (Paso 19, D120). Siempre
    # en out/ del proyecto (aunque se use --salida): es el registro de gasto de todo el equipo.
    costos = RegistroCostos(proyecto / CARPETA_SALIDA / ARCHIVO_COSTOS, "chat")
    agente = Agente(
        adaptador=adaptador, instrucciones=instrucciones, topes=topes, costos=costos
    )
    sesion = Sesion.nueva(
        hoy=opciones.hoy, raiz=raiz, carpeta_out=carpeta, usuario=opciones.usuario
    )
    print(
        f"Sesión {sesion.id} · {sesion.usuario} · hoy {sesion.hoy} · modelo {adaptador.modelo} · "
        f"{instrucciones.version}"
    )
    relativa = carpeta.resolve().relative_to(proyecto.resolve()).as_posix()
    print(
        f"Trabaja en {relativa}/ · topes: {topes.iteraciones} pasos por turno, "
        f"{topes.tokens_sesion} tokens por sesión. Escriba «salir» para terminar."
    )

    while True:
        try:
            texto = leer("\nUsted: ").strip()
        except EOFError:
            break
        if not texto:
            continue
        if texto.lower() in PALABRAS_PARA_SALIR:
            break
        turno = agente.responder(sesion, texto)
        imprimir_turno(turno, sesion, adaptador.modelo)
        resolver_tarjetas(agente, sesion, turno, leer, adaptador.modelo)

    print(f"\nFin de la sesión {sesion.id}: {sesion.uso.total} tokens, "
          f"{texto_costo(adaptador.modelo, sesion.uso)}.")
    return 0


if __name__ == "__main__":
    # Que las tildes y los símbolos salgan bien también en la consola de Windows.
    for flujo in (sys.stdout, sys.stdin):
        if isinstance(flujo, io.TextIOWrapper):
            flujo.reconfigure(encoding="utf-8")
    sys.exit(main())
