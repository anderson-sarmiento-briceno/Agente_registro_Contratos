# Módulo reutilizable · Registro de contratos vigentes

<!-- Archivo generado por scripts/exportar_modulo.py desde plantillas/leeme_modulo.md.j2. No lo edite a mano: cambie la fuente y vuelva a exportar. -->

Para que **otras plataformas de agentes** usen las mismas herramientas, el mismo comportamiento y el mismo conocimiento que el agente de la página. Nada de esto es una copia aparte: se genera desde las fuentes del proyecto.

| Pieza | Qué es | Sale de |
|---|---|---|
| Servidor MCP | Las 7 herramientas, para cualquier aplicación compatible con MCP | El registro de herramientas del código |
| `agent.md` | El comportamiento del agente (prompt v5) | `agente/prompt.md` |
| `skill/registro-contratos/SKILL.md` | El conocimiento del proceso (v2) y los valores de las reglas (v1) | `knowledge/` y `config/reglas.yaml` |

## 1. Conectar el servidor MCP

**En el equipo (stdio), con las 7 herramientas.** En Claude Code, un archivo `.mcp.json` en la carpeta del proyecto:

```json
{
  "mcpServers": {
    "registro-contratos": {
      "command": "uv",
      "args": ["run", "python", "scripts/servidor_mcp.py", "--usuario", "analista"]
    }
  }
}
```

En Claude Desktop, el mismo bloque en su archivo de configuración, agregando `"--directory", "<ruta del proyecto>"` al comienzo de `args`. Opciones: `--hoy AAAA-MM-DD`, `--salida out/mcp` (dónde trabaja, siempre dentro de `out/`) y `--usuario` (quién confirma).

**En línea, solo lectura:** `https://registro-contratos-onss.onrender.com/mcp` (transporte HTTP). Está abierto, así que solo trae las herramientas que no escriben:

| Herramienta | En línea |
|---|---|
| `contratos_leer_buzon` | sí |
| `contratos_extraer` | no (solo local) |
| `contratos_validar` | no (solo local) |
| `contratos_confirmar_campo` | no (solo local) |
| `contratos_registrar` | no (solo local) |
| `contratos_alertas` | sí |
| `contratos_consultar_maestro` | sí |

## 2. Usar el comportamiento y el conocimiento

- **Subagente:** copie `agent.md` a `.claude/agents/registro-contratos.md`. Su lista de herramientas ya usa los nombres del servidor MCP (`mcp__registro-contratos__…`).
- **Skill:** copie la carpeta `skill/registro-contratos/` a `.claude/skills/`. El agente la consulta cuando trabaja con el buzón o el maestro.
- En otra plataforma: el cuerpo de `agent.md` es el prompt del sistema y el de `SKILL.md`, el conocimiento.

## 3. La confirmación sigue en manos de la persona

`contratos_confirmar_campo` no se ejecuta porque el modelo lo pida. El servidor le muestra a **la persona** la tarjeta con el cambio exacto (por ejemplo, «Se escribirá «0» en valor de CM-2026-03») y solo lo hace si ella marca **Aprobar**. Para eso la aplicación debe soportar *elicitation* de MCP; si no la soporta, la herramienta no se ejecuta y lo explica.

## 4. Mantenerlo al día

Después de cambiar el prompt, el conocimiento, las reglas o una herramienta:

```powershell
uv run python scripts/exportar_modulo.py
```

Una prueba falla si `modulo/` no coincide con sus fuentes.
