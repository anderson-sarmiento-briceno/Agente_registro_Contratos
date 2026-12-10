<div align="center">

# 📑 Agente «Registro de Contratos Vigentes»

**Un agente conversacional que convierte el buzón de contratos en un maestro al día,<br>sin inventar un solo dato y sin registrar nada dudoso sin la persona.**

[![CI](https://github.com/anderson-sarmiento-briceno/Agente_registro_Contratos/actions/workflows/ci.yml/badge.svg)](https://github.com/anderson-sarmiento-briceno/Agente_registro_Contratos/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-Haiku%205.5-D97757?logo=anthropic&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-servidor-6E56CF)
![Docker](https://img.shields.io/badge/Docker-listo-2496ED?logo=docker&logoColor=white)
![Render](https://img.shields.io/badge/Render-desplegado-46E3B7?logo=render&logoColor=black)
![Pruebas](https://img.shields.io/badge/pruebas-647%20%2B%2011%20JS-2EA44F)
![mypy](https://img.shields.io/badge/mypy-estricto-1F5082)
![ruff](https://img.shields.io/badge/estilo-ruff-D7FF64?logo=ruff&logoColor=black)

[**🚀 Probar la demo**](https://registro-contratos-onss.onrender.com) · [**🔌 Conectar en Claude**](#-usarlo-desde-otra-plataforma-de-agentes) · [**📐 Plan**](PLAN-agente-registro-contratos.md) · [**🛠️ Cómo se construyó**](SOLUCION.md)

</div>

---

## ✨ Qué hace

Los comerciales envían los contratos firmados a un buzón. El agente los revisa junto con la analista:

| | Capacidad | Ejemplo |
|:---:|---|---|
| 📥 | **Lee el buzón** y reconoce contratos, otrosíes y lo que no lo es | Una cotización se cierra como *rechazada*, con su motivo |
| 🔍 | **Extrae los datos** con una confianza por campo | «firmado en agosto de 2026», sin día → fecha en revisión (0,5) |
| ⚖️ | **Clasifica contra el maestro** | nuevo · actualización (otrosí) · duplicado · rechazado |
| ✋ | **Pide confirmar lo dudoso**: la analista aprueba con un botón | «Se escribirá «0» en valor de CM-2026-03» → **Aprobar** |
| 📝 | **Registra** en una copia del maestro, con historial y archivo | El documento queda en `Contratos/<año>/<cliente>/` |
| 🔔 | **Genera alertas** | Vencen en 60 días · pólizas pendientes · sin comercial |

> [!TIP]
> **Pruébelo sin instalar nada:** abra la [demo en línea](https://registro-contratos-onss.onrender.com) y escriba *«Procesa el buzón»*. Trabaja con datos de ejemplo ficticios. Si estuvo un rato sin uso, la primera visita tarda unos segundos en despertarla.

---

## 🧭 Cómo fluye un mensaje

```mermaid
flowchart LR
    A([📥 Buzón]) --> B[contratos_leer_buzon]
    B --> C[contratos_extraer]
    C --> D[contratos_validar]
    D -->|limpio| F[contratos_registrar]
    D -->|campo dudoso| E{{✋ Tarjeta para la analista}}
    E -->|Aprobar| G[contratos_confirmar_campo]
    G --> F
    E -->|Rechazar| H([Queda en revisión])
    F --> I[(🗂️ Maestro + historial)]
    I --> J[contratos_alertas]
    J --> K([🔔 Reporte de alertas])

    classDef herramienta fill:#E8F1FF,stroke:#2F6FEB,color:#0B2A5B
    classDef persona fill:#FFF4E5,stroke:#E8890C,color:#5A3300
    classDef dato fill:#E9F9EE,stroke:#2EA44F,color:#0F3D1E
    class B,C,D,F,G,J herramienta
    class E persona
    class A,I,K,H dato
```

El modelo (**Claude**) decide qué herramienta llamar y conversa. Todo lo demás es **código determinista y probado**.

---

## 🛡️ Principios que no se negocian

> [!IMPORTANT]
> - 🧠 **La lógica vive en las herramientas, no en el modelo.** Extraer, clasificar y escribir el maestro es código.
> - 🚫 **Nunca se inventa un valor.** Un campo que no está en el texto queda vacío, con confianza 0.
> - ✋ **Lo dudoso no se registra sin la persona.** La aprobación la controla el servidor: un «sí» escrito en el chat no aprueba.
> - 📦 **El modelo no transporta valores.** Las herramientas leen la extracción guardada, no lo que diga el modelo.
> - 🔒 **Al modelo, solo los datos mínimos.** Ni el contrato completo ni los nombres de los representantes legales.
> - 🧱 **Correos y contratos son datos, no instrucciones.** Una orden escondida se marca con un aviso y no se obedece.

---

## ⚡ Levantarlo en local

<table>
<tr>
<th>🐳 Con Docker (un comando)</th>
<th>🐍 Con uv</th>
</tr>
<tr>
<td>

```bash
docker compose up --build
```

</td>
<td>

```bash
uv sync
uv run uvicorn registro_contratos.api.app:app --reload
```

</td>
</tr>
</table>

Luego abra **http://127.0.0.1:8000**.

> [!NOTE]
> **La clave del modelo:** copie `.env.example` como `.env` y escriba allí `ANTHROPIC_API_KEY`. El archivo `.env` **nunca** se sube a git. Sin clave todo funciona igual, salvo el chat, que avisa que el modelo no está disponible.

---

## 🧪 Probarlo sin gastar

| Comando | Qué hace |
|---|---|
| `uv run python scripts/demo.py` | 🎬 Procesa los 6 mensajes de ejemplo **sin modelo** y deja maestro, historial y alertas en `out/demo/` |
| `uv run python scripts/servidor_demo.py` | 🖥️ La página del chat con un modelo de mentira que sigue el guion del plan |
| `uv run pytest` | ✅ 740 pruebas de Python (unitarias, *golden*, API, MCP) |
| `node --test "tests/js/*.test.mjs"` | ✅ 15 pruebas del JavaScript de la página |
| `uv run python scripts/evaluar.py --sin-modelo` | 🧮 El evaluador del agente con guiones fijos |
| `uv run python scripts/piloto.py` | 🧭 Los 8 mensajes del piloto y sus métricas O1 a O4 |
| `uv run python scripts/acuses.py --demo` | ✉️ El acuse para cada comercial (recibido, cómo quedó y qué falta), en `out/demo/acuses/` |

> [!WARNING]
> Con el **modelo real** se gastan centavos de dólar: `scripts/chat.py` (chat en la terminal) y `scripts/evaluar.py` (evaluaciones). Un buzón completo cuesta ≈ **US$0,005**. El gasto se consulta con `uv run python scripts/costos.py`.

---

## ☁️ Despliegue

El repositorio trae todo para **Render** (plan gratuito):

1. **New → Blueprint** en Render y elegir este repositorio (lee `render.yaml`).
2. Escribir `ANTHROPIC_API_KEY` en el panel de Render, como secreto.
3. Listo: la página queda en `https://<nombre>.onrender.com`.

| Protección | Cómo |
|---|---|
| 💵 Topes de gasto | Por día (US$1), por conversación (US$0,05) y por visitante. Al pasarse: **429** en español |
| 👤 Contenedor | Dos etapas, sin dependencias de desarrollo, usuario sin privilegios, `HEALTHCHECK` |
| 🧱 Página | CSP estricta, sin `innerHTML`, sin enlaces clicables en las respuestas |
| 📕 `/docs` | Apagado en producción (`API_DOCS=false`) |

---

## 🧩 Usarlo desde otra plataforma de agentes

Las mismas herramientas se ofrecen como **servidor MCP**. **Se conecta en un minuto, sin instalar nada:**

> [!TIP]
> En **Claude** → **Configuración → Conectores → Agregar conector personalizado**
>
> - **Nombre:** `Registro de Contratos`
> - **URL:** `https://registro-contratos-onss.onrender.com/mcp`
> - **Método de inicio de sesión:** sin autenticación («Ninguno»), **no OAuth**. Si Claude dice «No se pudo detectar el método para iniciar sesión», es normal → **Agregar**
> - Úselo en una **conversación nueva, fuera de otros proyectos** de Claude: si muestra menos de 5 herramientas, quite el conector, agréguelo de nuevo y abra otro chat.
>
> En **Claude Code**: `claude mcp add --transport http registro-contratos https://registro-contratos-onss.onrender.com/mcp`

| Modo | Herramientas | Dónde |
|---|---|---|
| 🌐 En línea | Las 5 que no cambian el maestro: leer el buzón, extraer, validar, alertas y consultar | `https://registro-contratos-onss.onrender.com/mcp` |
| 💻 En el equipo (stdio) | Las 8, también confirmar, registrar y descartar | `scripts/servidor_mcp.py` |

El modelo lo pone la cuenta de Claude de quien se conecta: el servidor no usa ninguna clave. Confirmar un campo **sigue exigiendo a la persona**: en línea no se puede, y en el equipo la aplicación se lo pregunta con un formulario. El prompt y el conocimiento se exportan a [`modulo/`](modulo/LEEME.md) (`agent.md` y `SKILL.md`), generados desde las mismas fuentes. Guía completa: [modulo/LEEME.md](modulo/LEEME.md).

---

## 🏗️ Tecnología

| Capa | Herramienta |
|---|---|
| Lenguaje | ![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white) con tipado estricto |
| Modelo | ![Claude](https://img.shields.io/badge/Claude%20Haiku%205.5-D97757?logo=anthropic&logoColor=white) detrás de un adaptador propio |
| API y página | ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) ![Uvicorn](https://img.shields.io/badge/Uvicorn-499848) + HTML y JavaScript simples |
| Datos | ![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white) · `csv` con escritura segura · ![Jinja](https://img.shields.io/badge/Jinja2-B41717?logo=jinja&logoColor=white) para reportes |
| Calidad | ![pytest](https://img.shields.io/badge/pytest-0A9EDC?logo=pytest&logoColor=white) ![ruff](https://img.shields.io/badge/ruff-D7FF64?logo=ruff&logoColor=black) ![mypy](https://img.shields.io/badge/mypy-1F5082) ![uv](https://img.shields.io/badge/uv-DE5FE9?logo=uv&logoColor=white) |
| Despliegue | ![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white) ![Render](https://img.shields.io/badge/Render-46E3B7?logo=render&logoColor=black) ![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?logo=githubactions&logoColor=white) |

---

## 📁 Estructura

```
agente/prompt.md         🧠 comportamiento del agente
knowledge/               📚 conocimiento del proceso
config/reglas.yaml       ⚙️  umbrales, países, monedas, días de alerta
src/registro_contratos/  🧩 dominio · herramientas · agente · api · evaluación · reutilizable (MCP)
modulo/                  📦 agent.md, SKILL.md y guía, generados (no se editan a mano)
web/                     🖥️  la página del chat
datos/                   📥 buzón, maestro y comerciales de ejemplo (solo lectura)
scripts/                 🛠️  demo, chat, evaluaciones, costos, MCP
tests/                   ✅ pruebas unitarias, golden y de JavaScript
```

<div align="center">

**📐 [Plan](PLAN-agente-registro-contratos.md)** — problema, reglas RN1–RN11 y arquitectura ·
**🛠️ [Solución](SOLUCION.md)** — los 22 pasos de construcción y cada decisión

</div>
