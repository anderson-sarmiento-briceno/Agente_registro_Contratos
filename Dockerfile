# Contenedor del agente "Registro de Contratos Vigentes" (Paso 20, D126).
#
# Dos etapas:
#   1. "construccion": usa uv para instalar las dependencias exactas de uv.lock, sin las de
#      desarrollo (pytest, ruff, mypy… no van a producción).
#   2. "ejecucion": una imagen limpia de Python que solo recibe el entorno ya instalado y los
#      archivos que el programa lee. uv no viaja a producción.
#
# Por qué se conserva /app/src/registro_contratos: config.py calcula RAIZ_PROYECTO como "dos
# carpetas arriba de src/registro_contratos". Por eso el paquete se instala en modo editable
# (apunta a /app/src) y la raíz del proyecto dentro del contenedor es /app, donde viven
# config/, agente/, knowledge/, web/ y datos/.

# ---------------------------------------------------------------------------------------
# Etapa 1 · construcción
# ---------------------------------------------------------------------------------------
# Imagen oficial de uv con Python 3.13 (la misma versión que la etapa 2: el entorno virtual
# apunta al Python del sistema y debe existir igual en las dos).
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS construccion

WORKDIR /app

# UV_COMPILE_BYTECODE: compila los .py al instalar (el servidor arranca más rápido).
# UV_LINK_MODE=copy: copia los archivos en vez de enlazarlos (la caché no viaja a la etapa 2).
# UV_PYTHON_DOWNLOADS=never: usa el Python de la imagen, no descarga otro.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Primero solo las dependencias (sin nuestro código): esta capa queda en caché y no se
# reconstruye cuando cambia el código, solo cuando cambian pyproject.toml o uv.lock.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Ahora el código y la instalación del propio paquete (editable, ver arriba).
COPY src ./src
RUN uv sync --locked --no-dev

# ---------------------------------------------------------------------------------------
# Etapa 2 · ejecución
# ---------------------------------------------------------------------------------------
FROM python:3.13-slim-bookworm AS ejecucion

# PYTHONDONTWRITEBYTECODE: no escribe .pyc nuevos (el código ya viene compilado).
# PYTHONUNBUFFERED: los logs salen enseguida (Render los muestra en vivo).
# PATH: el entorno virtual primero, para que "uvicorn" y "python" sean los del proyecto.
# PORT: Render lo define al arrancar; en local se usa 8000.
# FORWARDED_ALLOW_IPS: uvicorn confía en el encabezado X-Forwarded-For que pone el proxy de
#   Render, para conocer la IP real del visitante (topes por visitante, D119). Ver la nota
#   de B8: esa IP la puede falsear un visitante; el tope en dólares del día no depende de ella.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PORT=8000 \
    FORWARDED_ALLOW_IPS="*" \
    API_DOCS=false

WORKDIR /app

# Un usuario sin privilegios: si alguien encontrara una falla en la aplicación, no tendría
# permisos de administrador dentro del contenedor.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

# El entorno ya instalado y el código.
COPY --from=construccion /app/.venv /app/.venv
COPY --from=construccion /app/src /app/src

# Los archivos que el programa lee: reglas, prompt, conocimiento, la página y los datos de
# ejemplo. Quedan del usuario root: el usuario "app" puede leerlos pero no cambiarlos
# (datos/ es solo lectura también aquí).
COPY config ./config
COPY agente ./agente
COPY knowledge ./knowledge
COPY web ./web
COPY datos ./datos

# out/ es lo único donde el programa escribe (maestro, historial, sesiones, costos, logs).
RUN mkdir -p /app/out && chown app:app /app/out

USER app

EXPOSE 8000

# Docker (y docker compose) revisan cada 30 s que el servidor responda en /api/health.
# Se usa Python porque la imagen slim no trae curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/api/health', timeout=4)"

# Un solo proceso (--workers 1): las conversaciones y los topes viven en memoria (D94); con
# varios procesos cada uno tendría los suyos. --proxy-headers: ver FORWARDED_ALLOW_IPS.
# "exec" deja a uvicorn como proceso principal, para que se apague limpio al detener.
CMD ["sh", "-c", "exec uvicorn registro_contratos.api.app:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers"]
