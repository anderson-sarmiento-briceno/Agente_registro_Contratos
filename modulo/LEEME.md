# Módulo reutilizable · Registro de contratos vigentes

<!-- Archivo generado por scripts/exportar_modulo.py desde plantillas/leeme_modulo.md.j2. No lo edite a mano: cambie la fuente y vuelva a exportar. -->

Para que **otras plataformas de agentes** usen las mismas herramientas, el mismo comportamiento y el mismo conocimiento que el agente de la página. Nada de esto es una copia aparte: se genera desde las fuentes del proyecto.

| Pieza | Qué es | Sale de |
|---|---|---|
| Servidor MCP | Las herramientas del agente, para Claude o cualquier aplicación compatible con MCP: 5 en línea y las 8 en el equipo | El registro de herramientas del código |
| `agent.md` | El comportamiento del agente (prompt v7) | `agente/prompt.md` |
| `skill/registro-contratos/SKILL.md` | El conocimiento del proceso (v2) y los valores de las reglas (v2) | `knowledge/` y `config/reglas.yaml` |

## 1. Conectarlo en un minuto (en línea, sin instalar nada)

En **Claude** (web o Claude Desktop):

1. **Configuración → Conectores** (en algunas versiones se llama **Plugins**) **→ Agregar conector personalizado**.
2. **Nombre:** `Registro de Contratos` · **URL:** `https://registro-contratos-onss.onrender.com/mcp`
3. **Método de inicio de sesión:** elige la opción **sin autenticación** («Ninguno»), no «OAuth».
   Claude puede proponer OAuth y mostrar el aviso «No se pudo detectar el método para iniciar
   sesión»: es normal, este servidor no pide inicio de sesión. No hace falta encabezado adicional.
4. Clic en **Agregar**. En un chat nuevo, active el conector en el menú de herramientas y pida, por ejemplo, *«lista los mensajes pendientes del buzón»*.
5. **Use una conversación nueva, fuera de otros proyectos de Claude.** Un proyecto con otros conectores puede mezclar sus herramientas con estas, y un chat viejo puede recordar una lista anterior. Si Claude muestra menos de 5 herramientas, quite el conector, vuelva a agregarlo y abra un chat nuevo.

En **Claude Code**, una sola línea:

```bash
claude mcp add --transport http registro-contratos https://registro-contratos-onss.onrender.com/mcp
```

Notas:

- Es una demostración abierta con datos de ejemplo ficticios: el aviso de que cualquiera con la URL puede usarla es normal.
- El servidor está en el plan gratuito de Render: si estuvo un rato sin uso, la primera conexión puede tardar cerca de un minuto.
- El modelo lo pone su propia cuenta de Claude: el servidor no usa ninguna clave.
- Claude pide permiso antes de usar cada herramienta: acéptelo.

En línea están las herramientas que **no cambian el maestro**. Confirmar campos y registrar se hacen en la página del agente (con el botón **Aprobar**) o en el equipo:

| Herramienta | En línea |
|---|---|
| `contratos_leer_buzon` | sí |
| `contratos_extraer` | sí |
| `contratos_validar` | sí |
| `contratos_confirmar_campo` | no (página o equipo) |
| `contratos_registrar` | no (página o equipo) |
| `contratos_descartar` | no (página o equipo) |
| `contratos_alertas` | sí |
| `contratos_consultar_maestro` | sí |

## 2. En el equipo (stdio), con las 8 herramientas

Requiere [uv](https://docs.astral.sh/uv/) y, en la carpeta del proyecto, `uv sync`.

**Claude Code**, desde la carpeta del proyecto:

```bash
claude mcp add registro-contratos -- uv run python scripts/servidor_mcp.py --usuario analista
```

**Claude Desktop**, en su archivo de configuración (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "registro-contratos": {
      "command": "uv",
      "args": ["run", "--directory", "<ruta del proyecto>", "python", "scripts/servidor_mcp.py", "--usuario", "analista"]
    }
  }
}
```

En Windows, la ruta va con barras dobles (`C:\\Users\\…`); después hay que cerrar Claude Desktop del todo y abrirlo de nuevo. Opciones: `--hoy AAAA-MM-DD`, `--salida out/mcp` (dónde trabaja, siempre dentro de `out/`) y `--usuario` (quién confirma).

## 3. Usar el comportamiento y el conocimiento

- **Subagente:** copie `agent.md` a `.claude/agents/registro-contratos.md`. Su lista de herramientas ya usa los nombres del servidor MCP (`mcp__registro-contratos__…`).
- **Skill:** copie la carpeta `skill/registro-contratos/` a `.claude/skills/`. El agente la consulta cuando trabaja con el buzón o el maestro.
- En otra plataforma: el cuerpo de `agent.md` es el prompt del sistema y el de `SKILL.md`, el conocimiento.

## 4. La confirmación sigue en manos de la persona

En línea no se puede confirmar ni registrar. En el equipo, `contratos_confirmar_campo` no se ejecuta porque el modelo lo pida. El servidor le muestra a **la persona** la tarjeta con el cambio exacto (por ejemplo, «Se escribirá «0» en valor de CM-2026-03») y solo lo hace si ella marca **Aprobar**. Para eso la aplicación debe soportar *elicitation* de MCP; si no la soporta, la herramienta no se ejecuta y lo explica.

## 5. Mantenerlo al día

Después de cambiar el prompt, el conocimiento, las reglas o una herramienta:

```powershell
uv run python scripts/exportar_modulo.py
```

Una prueba falla si `modulo/` no coincide con sus fuentes.
