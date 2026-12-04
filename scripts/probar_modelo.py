"""UNA llamada real al modelo, para comprobar que la clave, el modelo y las herramientas
funcionan (Paso 11). Gasta muy poco: unos miles de tokens con claude-haiku-5-5.

Qué hace:
  - le envía el prompt real del agente (desde el Paso 12: comportamiento, conocimiento y
    valores de reglas.yaml), le ofrece las 7 herramientas y le hace una pregunta;
  - muestra qué herramientas PIDIÓ, en orden y con sus argumentos, y su texto si escribió;
  - muestra los tokens usados (también los de caché) y un costo aproximado.
Qué NO hace:
  - no ejecuta ninguna herramienta (no lee el buzón ni escribe nada);
  - no le manda datos de contratos al modelo: solo el prompt, la pregunta y las definiciones;
  - no imprime la clave: solo dice si está o no en .env.

Uso:  uv run python scripts/probar_modelo.py
      uv run python scripts/probar_modelo.py --pregunta "¿Qué contratos vencen pronto?"
Termina con código 1 si no hay clave o si el modelo respondió con un error.
"""

import argparse
import io
import json
import sys

from pydantic import ValidationError

import registro_contratos.herramientas.contratos  # noqa: F401  (registra las herramientas)
from registro_contratos.agente.instrucciones import InstruccionesInvalidas, cargar_instrucciones
from registro_contratos.agente.llm.adaptador import AdaptadorLLM, definiciones_de
from registro_contratos.agente.llm.proveedor_anthropic import ProveedorAnthropic
from registro_contratos.agente.llm.tipos import ErrorLLM, Mensaje, Respuesta, Uso
from registro_contratos.config import Configuracion
from registro_contratos.dominio.reglas import ReglasInvalidas
from registro_contratos.dominio.validacion import describir_error_validacion
from registro_contratos.herramientas.base import REGISTRO

PREGUNTA_POR_DEFECTO = "¿Qué mensajes hay pendientes en el buzón de contratos?"

# Precio en dólares por millón de tokens (entrada, salida), del modelo por defecto.
# La caché se cobra aparte: leer cuesta 0,1 veces la entrada; escribir, 1,25 veces.
PRECIOS_POR_MILLON: dict[str, tuple[float, float]] = {"claude-haiku-5-5": (0.10, 0.50)}


def costo_aproximado(modelo: str, uso: Uso) -> float | None:
    """Costo en dólares de una llamada, o None si no se conoce la tarifa del modelo."""
    if modelo not in PRECIOS_POR_MILLON:
        return None
    entrada, salida = PRECIOS_POR_MILLON[modelo]
    tokens_entrada = uso.entrada + 0.1 * uso.cache_leida + 1.25 * uso.cache_escrita
    return (tokens_entrada * entrada + uso.salida * salida) / 1_000_000


def _imprimir_respuesta(respuesta: Respuesta, modelo: str) -> None:
    print("\nHerramientas que pidió el modelo, en orden:")
    if not respuesta.llamadas:
        print("  (ninguna)")
    for numero, llamada in enumerate(respuesta.llamadas, start=1):
        argumentos = json.dumps(llamada.argumentos, ensure_ascii=False)
        print(f"  {numero}. {llamada.nombre} {argumentos}")
    if respuesta.texto.strip():
        print(f"\nTexto del modelo:\n  {respuesta.texto.strip()}")
    uso = respuesta.uso
    print(f"\nMotivo de fin: {respuesta.motivo_fin}")
    print(
        f"Tokens: entrada {uso.entrada} · salida {uso.salida} · "
        f"caché leída {uso.cache_leida} · caché escrita {uso.cache_escrita}"
    )
    costo = costo_aproximado(modelo, uso)
    print(f"Costo aproximado: US${costo:.5f}" if costo is not None else "Costo: tarifa desconocida")
    if respuesta.id_solicitud:
        print(f"Id de la solicitud: {respuesta.id_solicitud}")


def main(argumentos: list[str] | None = None, adaptador: AdaptadorLLM | None = None) -> int:
    """`adaptador` solo lo pasan las pruebas (un ModeloFalso, sin red); si no se da, se
    crea el real con la configuración del .env."""
    lector = argparse.ArgumentParser(description="Una llamada real al modelo de lenguaje.")
    lector.add_argument("--pregunta", default=PREGUNTA_POR_DEFECTO, help="lo que se le pregunta")
    opciones = lector.parse_args(argumentos)

    try:
        if adaptador is None:
            config = Configuracion()
            print(f"Clave en .env: {'sí' if config.tiene_clave else 'no'}")
            print(f"Esfuerzo: {config.llm_esfuerzo or 'el del proveedor'}")
            adaptador = ProveedorAnthropic.desde_configuracion(config)
        # El prompt real: comportamiento + conocimiento + valores de reglas.yaml (Paso 12).
        instrucciones = cargar_instrucciones()
        herramientas = definiciones_de(REGISTRO)
        print(f"Instrucciones: {instrucciones.version} ({len(instrucciones.texto)} caracteres)")
        print(f"Modelo: {adaptador.modelo}")
        print(f"Herramientas ofrecidas ({len(herramientas)}): "
              + ", ".join(h.nombre for h in herramientas))
        print(f"Pregunta: {opciones.pregunta}")
        respuesta = adaptador.enviar(
            sistema=instrucciones.texto,
            mensajes=[Mensaje.del_usuario(opciones.pregunta)],
            herramientas=herramientas,
        )
    except ValidationError as error:
        # Un valor mal escrito en .env (por ejemplo LLM_ESFUERZO=alto).
        print("\nHay un valor no válido en el archivo .env:")
        for detalle in describir_error_validacion(error):
            print(f"  - {detalle}")
        return 1
    except (InstruccionesInvalidas, ReglasInvalidas) as error:
        # El prompt, el conocimiento o reglas.yaml están mal escritos: no se llama al modelo.
        print(f"\nNo se pudieron armar las instrucciones del agente: {error}")
        return 1
    except ErrorLLM as error:
        print(f"\nNo se pudo hablar con el modelo: {error.mensaje}")
        return 1

    _imprimir_respuesta(respuesta, adaptador.modelo)
    print("\n(No se ejecutó ninguna herramienta: esto solo prueba la conexión con el modelo.)")
    return 0


if __name__ == "__main__":
    # Que las tildes salgan bien también en la consola de Windows.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
