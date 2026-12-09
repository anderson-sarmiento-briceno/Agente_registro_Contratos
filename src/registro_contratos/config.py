"""Configuración del programa, leída de variables de entorno y del archivo .env.

Por qué pydantic-settings: valida los tipos al arrancar y da un error claro si
algo está mal escrito, en vez de fallar más tarde en medio de un proceso.
"""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_core import PydanticUseDefault
from pydantic_settings import BaseSettings, SettingsConfigDict

# Raíz del proyecto: este archivo está en src/registro_contratos/config.py,
# así que subimos dos carpetas desde src/registro_contratos. Todas las rutas
# del programa (datos/, out/) se resuelven desde aquí, no desde la carpeta
# donde se ejecute el comando.
RAIZ_PROYECTO = Path(__file__).resolve().parents[2]

MODELO_POR_DEFECTO = "claude-haiku-5-5"  # el económico, como dice el plan

# Cuánto "piensa" el modelo antes de responder (D58). Más esfuerzo = mejores decisiones
# en tareas difíciles, pero más tokens (más costo y más espera). Son los valores que
# acepta la API de Anthropic; cualquier otro se rechaza al arrancar.
Esfuerzo = Literal["low", "medium", "high", "xhigh", "max"]


class Configuracion(BaseSettings):
    """Valores configurables. Cada campo se llena con la variable de entorno del mismo
    nombre en mayúsculas (por ejemplo, `llm_modelo` ← `LLM_MODELO`)."""

    model_config = SettingsConfigDict(
        env_file=RAIZ_PROYECTO / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # otras variables del .env no rompen el arranque
    )

    # SecretStr esconde el valor al imprimirlo o al ir a un log: se ve "**********".
    # Es opcional porque el núcleo funciona sin modelo (principio 9).
    anthropic_api_key: SecretStr | None = None
    llm_modelo: str = MODELO_POR_DEFECTO
    # Vacío = el esfuerzo por defecto del proveedor (en claude-haiku-5-5 es "medium").
    # Un valor mal escrito (por ejemplo "alto") da un error claro al arrancar.
    llm_esfuerzo: Esfuerzo | None = None
    # Topes del ciclo del agente (D69, CA1 del plan). Si se alcanza uno, el agente se
    # detiene y el código explica qué alcanzó a hacer.
    # - Llamadas al modelo en UN turno (procesar el buzón completo pide varias por mensaje).
    llm_tope_iteraciones: Annotated[int, Field(ge=1, le=200)] = 25
    # - Tokens de TODA la sesión, contando entrada, salida y caché. Desde el Paso 19 (D122)
    #   es una red de seguridad: un solo turno del buzón completo llegó a 207 mil tokens,
    #   casi todos de caché (que cuesta una décima parte). El gasto real lo controlan los
    #   topes en dólares de la API (API_TOPE_USD_SESION y API_TOPE_USD_DIA).
    llm_tope_tokens_sesion: Annotated[int, Field(ge=1_000)] = 1_000_000

    # La API (Paso 16, D94 y D98).
    # - Conversaciones abiertas a la vez, en memoria. Si se llena, una nueva recibe 503.
    api_max_sesiones: Annotated[int, Field(ge=1, le=10_000)] = 50
    # - Minutos sin uso tras los que una conversación vence y se olvida.
    api_minutos_sesion: Annotated[int, Field(ge=1, le=24 * 60)] = 120
    # - Quién confirma en la web, hasta que haya inicio de sesión real (fase posterior).
    #   Lo pone el servidor, nunca el navegador ni el modelo.
    api_usuario: Annotated[str, Field(min_length=1, max_length=60)] = "analista"
    # - La fecha de "hoy" de las conversaciones web (D104), como `--hoy` en el chat de la
    #   terminal. Vacía = la fecha del servidor. Sirve para repetir el ejemplo del plan con
    #   2026-09-03. La decide el servidor, nunca el navegador.
    api_hoy: date | None = None
    # - /docs (la documentación interactiva) encendida o no (D123). Es la única página con una
    #   CSP más abierta (carga scripts de un CDN): en producción se apaga con API_DOCS=false.
    api_docs: bool = True
    # - El servidor MCP en línea en /mcp, sin las herramientas que cambian el maestro
    #   (Paso 21, D136 y D139).
    api_mcp: bool = True
    # - Nombres de servidor (Host) que /mcp acepta, separados por comas, además de 127.0.0.1
    #   y localhost. Es la protección contra "DNS rebinding": una página maliciosa no puede
    #   usar el navegador de alguien para hablar con un servidor MCP en su equipo.
    api_mcp_hosts: str = ""
    # - Render define esta variable sola con el nombre público del servicio
    #   (registro-contratos-onss.onrender.com): /mcp la acepta sin escribirla a mano.
    render_external_hostname: str | None = None

    # Topes de la demo abierta (Paso 19, D116). Al pasarse, la API responde 429 en español.
    # "Día" es el día UTC: el contador vuelve a cero a medianoche UTC (7 p. m. en Colombia).
    # - Por visitante (su IP): conversaciones nuevas y mensajes al día (un botón cuenta).
    api_tope_conversaciones_visitante_dia: Annotated[int, Field(ge=1)] = 5
    api_tope_mensajes_visitante_dia: Annotated[int, Field(ge=1)] = 60
    # - Por conversación: mensajes (botones incluidos) y dólares.
    api_tope_mensajes_sesion: Annotated[int, Field(ge=1)] = 40
    api_tope_usd_sesion: Annotated[float, Field(gt=0)] = 0.05
    # - Por día, para todo el servidor: conversaciones nuevas y dólares.
    api_tope_conversaciones_dia: Annotated[int, Field(ge=1)] = 100
    api_tope_usd_dia: Annotated[float, Field(gt=0)] = 1.00

    @field_validator(
        "anthropic_api_key", "llm_esfuerzo", "api_hoy", "render_external_hostname", mode="before"
    )
    @classmethod
    def _vacio_es_ausente(cls, valor: object) -> object:
        """Una variable escrita como `LLM_ESFUERZO=` (vacía) cuenta como no definida."""
        if isinstance(valor, str) and not valor.strip():
            return None
        return valor

    @field_validator("llm_modelo", mode="before")
    @classmethod
    def _modelo_vacio_es_por_defecto(cls, valor: object) -> object:
        """`LLM_MODELO=` vacío usa el modelo por defecto en vez de quedar en blanco."""
        if isinstance(valor, str) and not valor.strip():
            return MODELO_POR_DEFECTO
        return valor

    @field_validator(
        "llm_tope_iteraciones",
        "llm_tope_tokens_sesion",
        "api_max_sesiones",
        "api_minutos_sesion",
        "api_usuario",
        "api_docs",
        "api_mcp",
        "api_tope_conversaciones_visitante_dia",
        "api_tope_mensajes_visitante_dia",
        "api_tope_mensajes_sesion",
        "api_tope_usd_sesion",
        "api_tope_conversaciones_dia",
        "api_tope_usd_dia",
        mode="before",
    )
    @classmethod
    def _tope_vacio_es_por_defecto(cls, valor: object) -> object:
        """`LLM_TOPE_ITERACIONES=` (o cualquiera de estas) vacía usa el valor por defecto,
        en vez de fallar porque "" no es un número. PydanticUseDefault le dice eso a
        Pydantic."""
        if isinstance(valor, str) and not valor.strip():
            raise PydanticUseDefault
        return valor

    @property
    def tiene_clave(self) -> bool:
        """True si hay clave del modelo. Sirve para avisar con claridad cuando falta."""
        return self.anthropic_api_key is not None

    @property
    def hosts_mcp(self) -> list[str]:
        """Los nombres de servidor que acepta /mcp (D136): el equipo local, los de
        API_MCP_HOSTS y el de Render si existe. ":*" admite cualquier puerto."""
        nombres = ["127.0.0.1", "localhost"]
        nombres += [h.strip() for h in self.api_mcp_hosts.split(",") if h.strip()]
        if self.render_external_hostname:
            nombres.append(self.render_external_hostname)
        return [patron for nombre in nombres for patron in (nombre, f"{nombre}:*")]
