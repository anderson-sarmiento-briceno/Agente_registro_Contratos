# Agente «Registro de Contratos Vigentes»

Un agente conversacional que lee el buzón de contratos, extrae los datos de cada contrato u otrosí, los compara con el maestro y, con el visto bueno de la analista, registra los nuevos y las actualizaciones. Además genera las alertas de vencimientos y pólizas.

- **La lógica vive en el código, no en el modelo.** El modelo de lenguaje (Claude) solo decide qué herramienta llamar y conversa. La extracción, la clasificación y la escritura del maestro son código determinista y probado.
- **Nunca se inventa un valor.** Lo dudoso (confianza < 0,8) no se registra hasta que la analista lo aprueba con un botón que controla el servidor.

**Demo en línea:** https://registro-contratos-onss.onrender.com (con datos de ejemplo ficticios; si estuvo un rato sin uso, la primera visita tarda en despertarla).

Más detalle en [el plan](PLAN-agente-registro-contratos.md) (diseño y reglas) y en [la solución](SOLUCION.md) (cómo se construyó, paso a paso).

## Levantarlo en local con un comando

Con **Docker** (Docker Desktop abierto):

```bash
docker compose up --build
```

Luego se abre **http://127.0.0.1:8000**. Para detenerlo: `Ctrl+C`.

Sin Docker, con [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run uvicorn registro_contratos.api.app:app --reload
```

### La clave del modelo

Copie `.env.example` como `.env` y escriba allí `ANTHROPIC_API_KEY`. El archivo `.env` nunca se sube a git. **Sin clave todo funciona igual** salvo el chat, que avisa que el modelo no está disponible. Las demás variables (modelo, topes de gasto, fecha de referencia) están explicadas en `.env.example`.

## Probarlo sin gastar

| Comando | Qué hace |
|---|---|
| `uv run python scripts/demo.py` | Procesa los 6 mensajes de ejemplo sin modelo y deja el maestro, el historial y las alertas en `out/demo/`. |
| `uv run python scripts/servidor_demo.py` | La página del chat con un modelo de mentira que sigue el guion de ejemplo del plan. |
| `uv run pytest` | Las pruebas de Python. |
| `node --test "tests/js/*.test.mjs"` | Las pruebas del JavaScript de la página. |
| `uv run python scripts/evaluar.py --sin-modelo` | Revisa el evaluador con guiones fijos. |

Con el modelo real (gastan unos centavos de dólar): `scripts/chat.py` (chat en la terminal) y `scripts/evaluar.py` (evaluaciones del agente). El gasto se consulta con `uv run python scripts/costos.py`.

## Despliegue

El repositorio trae un `Dockerfile` (dos etapas, sin dependencias de desarrollo, usuario sin privilegios y revisión de salud en `/api/health`) y un `render.yaml` para **Render** (plan gratuito):

1. En Render: **New → Blueprint** y elegir este repositorio.
2. Render pide `ANTHROPIC_API_KEY`: se escribe en su panel, como secreto.
3. Al terminar, la página queda en `https://<nombre>.onrender.com`.

Ya en línea, la demo tiene topes de gasto: por día, por conversación y por visitante. Al pasarse, responde en español con el código 429. En el plan gratuito el servicio se duerme tras 15 minutos sin uso, y su disco se borra al reiniciar.

## Usarlo desde otra plataforma de agentes

Las mismas herramientas se ofrecen como **servidor MCP**: por stdio, las 7 (`scripts/servidor_mcp.py`), y en línea, en `/mcp`, solo las de lectura. El prompt y el conocimiento se exportan a `modulo/` (`agent.md` y `SKILL.md`). Cómo conectarlo a Claude Code o Claude Desktop: [modulo/LEEME.md](modulo/LEEME.md).

## Estructura

```
agente/prompt.md         comportamiento del agente
knowledge/               conocimiento del proceso
config/reglas.yaml       umbrales, países, monedas, días de alerta
src/registro_contratos/  dominio · herramientas · agente · api · evaluación · reutilizable (MCP)
modulo/                  agent.md, SKILL.md y guía, generados (no se editan a mano)
web/                     la página del chat
datos/                   buzón, maestro y comerciales de ejemplo (solo lectura)
scripts/                 demo, chat, evaluaciones, costos
tests/                   pruebas unitarias, golden y de JavaScript
```
