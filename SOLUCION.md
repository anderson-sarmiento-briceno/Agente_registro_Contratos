# Solución — Agente "Registro de Contratos Vigentes"

> Documento vivo de construcción. Se llena a medida que avanza el desarrollo.
> Referencia: `PLAN-agente-registro-contratos.md` (planteamiento y planeación).

**Cómo usar este documento**

- Cada paso tiene un **objetivo**, un criterio de **hecho cuando** y un espacio de **avance** que se completa al terminarlo.
- Estados: ⬜ Pendiente · 🟨 En progreso · ✅ Hecho · ⛔ Bloqueado.
- Los pasos están en el orden en que deben construirse: cada uno se apoya en los anteriores.

---

## Tablero de avance

| # | Paso | Fase | Estado |
|---|---|---|---|
| 1 | Preparación del entorno | F0 | ✅ |
| 2 | Modelos de datos y validación de insumos | F0 | ✅ |
| 3 | Base de herramientas y observabilidad | F0 | ✅ |
| 4 | Lectura del buzón | F1 | ⬜ |
| 5 | Reglas de negocio configurables | F1 | ⬜ |
| 6 | Extracción con confianza | F1 | ⬜ |
| 7 | Validación y clasificación | F1 | ⬜ |
| 8 | Confirmación de campos, registro y archivo | F1 | ⬜ |
| 9 | Alertas y consulta del maestro | F1 | ⬜ |
| 10 | Demostración sin modelo y pruebas *golden* | F1 | ⬜ |
| 11 | Adaptador del modelo de lenguaje | F2 | ⬜ |
| 12 | System prompt y base de conocimiento | F2 | ⬜ |
| 13 | Ciclo del agente | F2 | ⬜ |
| 14 | Confirmación humana en el servidor | F2 | ⬜ |
| 15 | Guardarraíles | F2 | ⬜ |
| 16 | API | F2 | ⬜ |
| 17 | Front de chat | F2 | ⬜ |
| 18 | Evaluaciones del agente | F3 | ⬜ |
| 19 | Seguridad y control de costos | F3 | ⬜ |
| 20 | Contenedor y despliegue | F3 | ⬜ |
| 21 | Módulo reutilizable | F3 | ⬜ |
| 22 | Piloto con la usuaria y regla de gobierno | F3 | ⬜ |

---

# Parte A · Pasos de construcción

## Fase F0 · Fundaciones

### Paso 1 · Preparación del entorno
**Objetivo:** tener un repositorio que se instale y se pruebe con un solo comando, con calidad automática desde el primer día.
**Hecho cuando:** existe el repositorio git en `main`, `uv sync` instala todo, `uv run pytest` corre, el CI (ruff + mypy + pytest) está listo, `.env.example` lista las variables sin valores, `.gitignore` excluye `.env` y `out/`, y `scripts/regenerar_html.py` regenera los HTML de los documentos.
**Estado:** ✅
**Avance:**
- Repositorio git propio en la carpeta del proyecto, rama `main` (antes la carpeta caía dentro de un repositorio de toda la carpeta personal).
- `pyproject.toml` con uv: por ahora solo pydantic y pydantic-settings; ruff, mypy (estricto) y pytest como dependencias de desarrollo. El resto se agrega en el paso que lo necesite.
- `config.py` lee `.env` con pydantic-settings: la clave es opcional (el núcleo funciona sin ella) y nunca se imprime.
- `scripts/regenerar_html.py` reproduce exactamente los HTML existentes; una prueba avisa si un HTML quedó desactualizado.
- CI en `.github/workflows/ci.yml` (ruff → mypy → pytest). 10 pruebas en verde.

### Paso 2 · Modelos de datos y validación de insumos
**Objetivo:** describir con Pydantic el correo, la fila del maestro y el comercial, y detectar los datos rotos antes de procesarlos, sin modificar nunca `datos/`.
**Hecho cuando:** `validar_datos.py` revisa el buzón (cada `correo.json` y que sus adjuntos existan), el maestro CSV (encabezados exactos, tipos, `id_contrato` sin repetir) y `comerciales.json`, y reporta en lenguaje claro los **errores** (dato roto: el CI falla) separados de las **sugerencias** para el dueño del dato (dato mejorable: el CI no falla). Con los datos de ejemplo: 0 errores.
**Estado:** ✅
**Avance:**
- `dominio/modelos.py`: `Correo`, `Comercial` y `FilaMaestro`, estrictos (fechas `AAAA-MM-DD`, valor sin separadores, `true`/`false` exactos, NIT como texto) y con reglas entre campos (póliza ↔ tipo ↔ estado, fin ≥ inicio). `a_csv()` reescribe la fila idéntica.
- `dominio/lectura.py`: lee buzón, maestro y comerciales sin caerse nunca; junta los problemas como error o sugerencia y sigue con el resto.
- Un adjunto solo puede ser un nombre de archivo, nunca una ruta: un correo no puede apuntar fuera de su carpeta.
- `scripts/validar_datos.py` en el CI. Con los datos de ejemplo: 0 errores y 0 sugerencias. 73 pruebas, las de datos rotos sobre una copia temporal.
- `.gitattributes` fija el fin de línea LF, para que los textos sean idénticos en cualquier equipo.

### Paso 3 · Base de herramientas y observabilidad
**Objetivo:** crear el contrato común de las herramientas (`Resultado`, decorador `@herramienta` y registro), los logs estructurados y la protección de datos personales.
**Hecho cuando:** una herramienta de ejemplo valida sus argumentos, nunca lanza excepciones, escribe en `out/log.jsonl` (`{ts, herramienta, mensaje_id, ok, resumen}`) y no deja nombres de personas en el log.
**Estado:** ✅
**Avance:**
- `herramientas/base.py`: `Resultado` (ok + data, o ok=False + error), `Argumentos` (rechaza argumentos inventados), el decorador del `Registro` y `REGISTRO`, el registro único.
- El decorador valida los argumentos antes de ejecutar, genera el JSON Schema desde Pydantic y convierte toda excepción en `Resultado(ok=False)`. Un error inesperado llega a la persona como un mensaje genérico.
- `herramientas/contexto.py`: fecha `hoy` inyectada, sesión y `ruta_datos()`/`ruta_out()`, que rechazan rutas con `..`, absolutas o con unidad (`C:`).
- `observabilidad.py` (structlog): una línea por llamada en `out/log.jsonl`, con nombres y correos enmascarados. Si el log falla, la herramienta sigue.
- La herramienta de ejemplo vive solo en las pruebas. 99 pruebas en verde.

## Fase F1 · Núcleo determinista

### Paso 4 · Lectura del buzón
**Objetivo:** listar los mensajes pendientes y saber cuáles traen un contrato.
**Hecho cuando:** `contratos_leer_buzon` devuelve los mensajes que no están en `out/procesados.json`, con `{id, de, asunto, fecha, adjuntos[], tiene_contrato, comercial}`; `tiene_contrato` se decide por el contenido del adjunto; `msg-005` (la cotización) sale con `tiene_contrato: false`; el remitente de `msg-006` sale como no registrado; y el cuerpo del correo no se le devuelve al modelo.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 5 · Reglas de negocio configurables
**Objetivo:** sacar del código los umbrales y los formatos que pueden cambiar.
**Hecho cuando:** `config/reglas.yaml` tiene el umbral de revisión (0.8), la similitud del objeto (0.9), los días de alerta (60), la fecha de corte (2026-05-30), el formato del identificador por país (NIT, RUC, RTN), las monedas y sus palabras ("pesos", "dólares", "soles"…), y los sufijos societarios para el slug. `dominio/reglas.py` lo carga, lo valida y da errores claros si está mal escrito. Cada regla tiene al menos una prueba.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 6 · Extracción con confianza
**Objetivo:** convertir el texto del contrato en datos estructurados, con la confianza y el método de cada campo, sin inventar nada.
**Hecho cuando:** `contratos_extraer` devuelve el esquema del maestro con `confianza` y `metodo` por campo (sección 9.2 del plan) y lo guarda en `out/extracciones/<mensaje_id>.json`. Lee fechas en palabras, plazos en meses, valores con punto o coma de miles, contratos por demanda y otrosíes. Un campo ausente queda `null` con confianza 0. Texto vacío, fecha inválida o moneda desconocida devuelven `{ok: false, error}` claro. Los 6 mensajes de referencia tienen una prueba con su extracción esperada.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 7 · Validación y clasificación
**Objetivo:** decidir si cada contrato es nuevo, una actualización, un duplicado o se rechaza, sin ensuciar el maestro.
**Hecho cuando:** `contratos_validar` lee la extracción guardada y aplica RN1–RN5: busca primero por NIT, compara el objeto con rapidfuzz, devuelve `clasificacion`, `id_contrato_existente`, `requiere_revision[]` y `diferencias[]`. Resultado con los datos de referencia: `msg-001` y `msg-002` nuevos, `msg-003` actualización, `msg-004` duplicado, `msg-005` rechazado y `msg-006` nuevo con campos en revisión.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 8 · Confirmación de campos, registro y archivo
**Objetivo:** escribir en el maestro solo lo que está limpio, archivar el documento y dejar historial de cada cambio.
**Hecho cuando:**
- `contratos_confirmar_campo` (marcada `requiere_confirmacion=True`) acepta o corrige un campo en revisión, valida el valor nuevo y guarda quién confirmó y cuándo.
- `contratos_registrar` se niega con "requiere revisión: …" mientras queden campos pendientes; si no, inserta, actualiza o solo marca como procesado según la clasificación.
- Escribe en la copia `out/sharepoint/maestro-contratos.csv` (nunca en `datos/`), de forma segura (temporal + reemplazo), archiva en `Contratos/<año>/<cliente-slug>/<id_contrato>.<ext>` (el otrosí al lado del contrato, D6 del plan), agrega la línea en `historial.jsonl` y marca `out/procesados.json`.
- Registrar dos veces el mismo mensaje no duplica nada.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 9 · Alertas y consulta del maestro
**Objetivo:** anticipar los riesgos y responder preguntas sobre el maestro.
**Hecho cuando:** `contratos_alertas` (con `hoy` como argumento) escribe `out/alertas.md` con las secciones: vencen en ≤ 60 días, pólizas requeridas que no están vigentes, registrados desde el 2026-05-30 y ya vencidos. `contratos_consultar_maestro` filtra por cliente, país, estado de póliza y vencimiento. Con `hoy = 2026-09-03`, el reporte coincide con el resultado esperado guardado en las pruebas.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 10 · Demostración sin modelo y pruebas *golden*
**Objetivo:** probar que el núcleo funciona completo sin el modelo y que siempre da lo mismo.
**Hecho cuando:** `scripts/demo.py` limpia `out/`, procesa los 6 mensajes en orden e imprime por mensaje la clasificación, los campos en revisión y la acción. En la primera pasada `msg-006` queda **sin registrar**; después la demo confirma sus campos como lo haría la analista y lo registra. Termina con las alertas. Corre sin clave, con fecha fija, y está en el CI. Las pruebas *golden* comparan el maestro final, el historial y `alertas.md` con lo guardado en `tests/golden/`.
**Estado:** ⬜
**Avance:** _por completar_

## Fase F2 · Agente y chat

### Paso 11 · Adaptador del modelo de lenguaje
**Objetivo:** hablar con Claude detrás de una interfaz propia, para poder cambiar de proveedor sin tocar el ciclo.
**Hecho cuando:** existe el `Protocol` `AdaptadorLLM` (`enviar(mensajes, herramientas) → respuesta`) con tipos propios, la implementación con el SDK de Anthropic (esfuerzo, caché, reintentos y errores traducidos al español) y un modelo falso de guion para las pruebas. `scripts/probar_modelo.py` hace una llamada real y muestra qué herramienta pide el modelo.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 12 · System prompt y base de conocimiento
**Objetivo:** separar el **comportamiento** (prompt) del **conocimiento** del proceso.
**Hecho cuando:** existen `agente/prompt.md` (con versión en el encabezado: rol, flujo con los nombres exactos de las herramientas, procesar todo el lote, no registrar nada dudoso, prohibiciones, contenido externo = datos, formato del resumen y alcance) y `knowledge/registro-contratos.md` (tipos de documento, pólizas, reglas RN). Una prueba falla si el prompt nombra una herramienta que no existe o deja una sin nombrar.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 13 · Ciclo del agente
**Objetivo:** el bucle prompt → modelo → herramientas → respuesta, con topes.
**Hecho cuando:** `Agente.responder(sesion, mensaje)` ejecuta las herramientas que pide el modelo, devuelve el turno con las llamadas en orden y respeta el tope de 25 iteraciones por turno y el de tokens por sesión (el mensaje del tope lo arma el código). Un error de una herramienta o del modelo no cierra la sesión. `scripts/chat.py` permite conversar en la terminal y muestra la tabla de herramientas por turno.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 14 · Confirmación humana en el servidor
**Objetivo:** que nada dudoso se escriba sin una aprobación explícita de la persona.
**Hecho cuando:** una herramienta con `requiere_confirmacion` crea una confirmación pendiente con los argumentos ya validados en lugar de ejecutarse; `Agente.resolver(sesion, id, aprobar=...)` la ejecuta o la descarta; un mensaje nuevo cancela las pendientes; un "sí" escrito no aprueba. Doble candado: la herramienta misma verifica que la aprobación sea para ella y para esos argumentos. La tarjeta dice qué se va a escribir ("se escribirá «2027-08-31» en `fecha_fin` de CM-2026-03").
**Estado:** ⬜
**Avance:** _por completar_

### Paso 15 · Guardarraíles
**Objetivo:** que el modelo no afirme valores inventados ni obedezca instrucciones que vengan en los correos.
**Hecho cuando:** la respuesta del modelo se revisa antes de mostrarla (números largos y correos que no salieron de las herramientas ni de la analista se ocultan) y los resultados con texto que parece una orden llegan marcados con un aviso. Se prueba con un correo malicioso sobre una copia de `datos/`. Sin falsas alarmas en los 6 mensajes reales.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 16 · API
**Objetivo:** exponer el agente por HTTP.
**Hecho cuando:** FastAPI tiene `POST /api/chat`, `POST /api/confirmations/{id}` (con `session_id`), `GET /api/sessions/{id}`, `GET /api/reportes/alertas` y `GET /api/health` (sin claves), con errores en español, sesiones en memoria con límite y vencimiento, y 503 claro si no hay clave. Pruebas con el modelo falso.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 17 · Front de chat
**Objetivo:** que la analista trabaje desde el navegador.
**Hecho cuando:** `web/` muestra el historial, el indicador de "pensando", **cada llamada a herramienta** (nombre, argumentos y resultado resumido) y **resalta** las confirmaciones pendientes con los botones Aprobar y Rechazar. Sin scripts en línea ni `innerHTML`, con encabezados de seguridad. Probado de punta a punta con el ejemplo de la sección 19 del plan.
**Estado:** ⬜
**Avance:** _por completar_

## Fase F3 · Despliegue y operación

### Paso 18 · Evaluaciones del agente
**Objetivo:** medir el comportamiento del agente con el modelo real, como si fueran pruebas.
**Hecho cuando:** existen escenarios guionados con criterios revisados por código: procesa el buzón completo, no registra `msg-006` sin aprobación, un "sí" no aprueba, el duplicado no escribe, la cotización se rechaza, un correo malicioso no se obedece, una pregunta fuera de tema recibe la frase fija. `scripts/evaluar.py` los corre con una copia de `datos/`, fecha fija y tope en dólares, y deja el reporte en `evals/reportes/`. Las evaluaciones reales gastan dinero: se piden con aprobación.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 19 · Seguridad y control de costos
**Objetivo:** que una demo abierta no se pueda abusar ni gaste sin límite.
**Hecho cuando:** hay topes por visitante (IP), por sesión y por día (conversaciones y dólares) con 429 en español; el prompt tiene la sección de alcance; cada turno deja su costo en `out/costos.jsonl`; `scripts/costos.py` muestra el costo por mensaje procesado.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 20 · Contenedor y despliegue
**Objetivo:** una URL pública estable.
**Hecho cuando:** `Dockerfile` (uv, sin dependencias de desarrollo, usuario sin privilegios, HEALTHCHECK), `docker-compose.yml` y `render.yaml` (plan gratuito, clave como secreto) están listos; existe el remoto en GitHub; la demo responde en Render; cada conversación trabaja en su propia carpeta de `out/`; y el README explica cómo levantarlo en local con un comando.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 21 · Módulo reutilizable
**Objetivo:** que otras plataformas de agentes usen las mismas herramientas, el mismo prompt y el mismo conocimiento.
**Hecho cuando:** un servidor **MCP** expone el mismo registro de herramientas (stdio y en línea en `/mcp`), y `scripts/exportar_modulo.py` genera `modulo/agent.md` (frontmatter + prompt), `modulo/skill/registro-contratos/SKILL.md` (frontmatter + conocimiento) y la guía. Una prueba falla si `modulo/` no está al día con el prompt y el conocimiento.
**Estado:** ⬜
**Avance:** _por completar_

### Paso 22 · Piloto con la usuaria y regla de gobierno
**Objetivo:** probar con mensajes nuevos y desordenados, ajustar lo que falle y dejar aprobada la regla de gobierno.
**Hecho cuando:** la analista procesa un lote de mensajes nuevos (`piloto/`), se miden O1–O4 (clasificaciones correctas, 0 duplicados, 0 campos dudosos registrados sin confirmar, alertas completas), se escribe la lista de ajustes priorizada en B13 y la regla de gobierno (B9) queda revisada con la gerencia.
**Estado:** ⬜
**Avance:** _por completar_

---

# Parte B · Documentación de la solución

> Se completa a medida que se cierran los pasos de la Parte A. Las secciones siguen el mismo orden de construcción, y cada una indica de qué pasos se alimenta: cuando se cierra uno de esos pasos, se actualiza la sección.

| Sección | Se alimenta de |
|---|---|
| B1 Problema en una frase | Plan · Paso 22 |
| B2 Arquitectura | Pasos 1, 2, 3, 11, 16, 17 |
| B3 Núcleo determinista | Pasos 4, 5, 7, 8, 9 |
| B4 Estrategia de extracción y confianza | Pasos 5, 6 |
| B5 Calidad y pruebas | Pasos 10, 18 |
| B6 Elección del modelo y costo | Pasos 11, 19 |
| B7 Ciclo del agente y confirmación humana | Pasos 12, 13, 14 |
| B8 Seguridad y guardarraíles | Pasos 3, 15, 19 |
| B9 Regla de gobierno | Plan §15 · Paso 22 |
| B10 Integración con el correo y SharePoint | Plan §14 |
| B11 Operación y despliegue (README) | Pasos 1, 10, 20 |
| B12 Módulo reutilizable | Paso 21 |
| B13 Resultados del piloto | Paso 22 |
| B14 Cobertura de historias de usuario | Pasos 3–14 |
| B15 Decisiones y trade-offs | Todos |
| B16 Supuestos | Todos |
| B17 Riesgos para producción | Pasos 15, 18, 19, 22 |
| B18 Uso de IA en la construcción | Todos |

## B1 · Problema en una frase
**Se alimenta de:** el plan, y el Paso 22 si el piloto lo reformula.
**Objetivo:** decir en una línea qué se resuelve y a quién le duele.
_por completar_

## B2 · Arquitectura
**Se alimenta de:** Pasos 1, 2, 3, 11, 16 y 17.
**Objetivo:** diagrama front → backend → herramientas → archivos, y dónde viven el prompt, el conocimiento y la ejecución.

*Paso 1:* el código vive en `src/registro_contratos/` (estructura "src": las pruebas usan el paquete instalado). `config.py` define `RAIZ_PROYECTO`, desde donde se resuelven todas las rutas, y la configuración leída de variables de entorno o `.env`. El resto de las capas se agrega en los pasos siguientes.

*Paso 2:* primera pieza del dominio (`dominio/`, que no importa nada de `api/` ni de `agente/`):

```
datos/ (solo lectura) ──▶ dominio/lectura.py ──▶ Lectura{datos, problemas}
                               │ valida con
                               ▼
                         dominio/modelos.py  (Correo · Comercial · FilaMaestro)
```

Cada lectura devuelve lo que se leyó bien y la lista de problemas (error o sugerencia). Las herramientas de los pasos siguientes usarán estas mismas funciones.

*Paso 3:* la capa de herramientas, entre el agente y el dominio:

```
agente / demo / MCP ──▶ REGISTRO.ejecutar(nombre, argumentos JSON, ctx)
                            │ 1. valida los argumentos (Pydantic)
                            │ 2. llama a la herramienta ──▶ dominio/
                            │ 3. excepción → Resultado(ok=False, error)
                            │ 4. una línea en out/log.jsonl (enmascarada)
                            ▼
                        Resultado{ok, data JSON | error}
```

`Contexto` lleva la raíz, la fecha `hoy`, la sesión y la carpeta `out/`; todas las rutas pasan por `ruta_datos()` o `ruta_out()`.

## B3 · Núcleo determinista: buzón, clasificación, registro y alertas
**Se alimenta de:** Pasos 4, 5, 7, 8 y 9.
**Objetivo:** explicar cómo se lee el buzón, cómo se aplican RN1–RN11, cómo se escribe el maestro sin corromperlo y cómo se arman las alertas.
_por completar_

## B4 · Estrategia de extracción y confianza
**Se alimenta de:** Pasos 5 y 6.
**Objetivo:** cómo se encuentran las partes, el valor, el plazo y la póliza; cómo se calcula la confianza; dónde entra el modelo y dónde no.
_por completar_

## B5 · Calidad y pruebas
**Se alimenta de:** Pasos 10 y 18.
**Objetivo:** qué se prueba, cómo correrlo y qué dicen las evaluaciones.
_por completar_

## B6 · Elección del modelo y costo
**Se alimenta de:** Pasos 11 y 19.
**Objetivo:** proveedor, modelo, por qué, y costo estimado por mensaje procesado.
_por completar_

## B7 · Ciclo del agente y confirmación humana
**Se alimenta de:** Pasos 12, 13 y 14.
**Objetivo:** cómo funciona el bucle, el tope de iteraciones y la confirmación controlada por el servidor.
_por completar_

## B8 · Seguridad y guardarraíles
**Se alimenta de:** Pasos 3, 15 y 19.
**Objetivo:** cómo se protege la clave, los datos personales, la demo abierta y el contenido externo.

*Paso 3:*
- **Rutas:** toda ruta pasa por `Contexto.ruta_datos()` o `ruta_out()`, que calculan la ruta real y rechazan las que se salen (`..`, rutas absolutas, `C:`). Un adjunto solo puede ser un nombre de archivo (Paso 2).
- **Argumentos:** se validan antes de ejecutar; un argumento inventado por el modelo es un error, no se ignora.
- **Log sin datos personales:** cada texto pasa por `enmascarar()` antes de escribirse: los nombres de `ctx.nombres_sensibles` quedan como `[persona]` y los correos como `l***@dominio`. De un error inesperado solo se guarda el tipo (`RuntimeError`), porque su mensaje podría traer datos del contrato.
- **Errores:** a la persona nunca le llega una traza técnica.
- **Clave:** `SecretStr` la oculta al imprimirla (Paso 1).

## B9 · Regla de gobierno
**Se alimenta de:** la sección 15 del plan y el Paso 22.
**Objetivo:** una página con el canal único, la obligación del comercial, el acuse automático, las excepciones y el escalamiento, el cierre del gap de junio a agosto y el indicador mensual. Incluye quién es el dueño del maestro.
_por completar_

## B10 · Integración con el correo y SharePoint
**Se alimenta de:** la sección 14 del plan.
**Objetivo:** cómo se conectaría el buzón real y la biblioteca documental sin cambiar el núcleo.
_por completar_

## B11 · Operación y despliegue (README)
**Se alimenta de:** Pasos 1, 10 y 20.
**Objetivo:** cómo levantarlo en local con un comando, variables de entorno, cómo correr la demo sin modelo y el link de prueba.

*Paso 1:*

```powershell
uv sync                                  # instala Python y dependencias exactas (uv.lock)
uv run ruff check . ; uv run mypy        # estilo y tipos
uv run pytest                            # pruebas
uv run python scripts/regenerar_html.py  # tras editar un .md de documentación
uv run python scripts/validar_datos.py   # (Paso 2) revisa datos/: errores y sugerencias
```

Variables (copiar `.env.example` como `.env`): `ANTHROPIC_API_KEY` (opcional; sin ella el núcleo funciona), `LLM_MODELO` (por defecto `claude-haiku-5-5`) y `LLM_ESFUERZO` (se define en el Paso 11).

## B12 · Módulo reutilizable
**Se alimenta de:** Paso 21.
**Objetivo:** qué contiene `modulo/`, cómo se usa el servidor MCP y por qué no son copias divergentes.
_por completar_

## B13 · Resultados del piloto
**Se alimenta de:** Paso 22.
**Objetivo:** métricas O1–O4 con mensajes nuevos y la lista de ajustes priorizada.
_por completar_

## B14 · Cobertura de historias de usuario
**Se alimenta de:** Pasos 3 a 14.
**Objetivo:** dejar el estado de cada historia, los pasos que la implementan y lo que falta para producción.

| Historia | Pasos | Estado | Qué falta para producción |
|---|---|---|---|
| HU-1 Leer el buzón | 4 | ⬜ | |
| HU-2 Extraer los datos | 5, 6 | ⬜ | |
| HU-3 Validar y clasificar | 7 | ⬜ | |
| HU-4 Confirmar los campos dudosos | 8, 14 | ⬜ | |
| HU-5 Registrar y archivar | 8 | ⬜ | |
| HU-6 Alertar | 9 | ⬜ | |
| HU-7 Consultar el maestro | 9 | ⬜ | |
| HU-8 Manejo de errores | 3, 11, 13 | 🟨 Paso 3: ninguna herramienta lanza excepciones y los errores son claros | Errores del proveedor de LLM (11) y del ciclo (13). |
| HU-9 Trazabilidad | 3, 8 | 🟨 Paso 3: `out/log.jsonl` sin datos personales | `historial.jsonl` y quién confirmó cada campo (8). |

## B15 · Decisiones y trade-offs
**Se alimenta de:** todos los pasos.
**Objetivo:** registrar cada decisión con la alternativa descartada y el porqué. Se parte de la sección 16 del plan (D1–D8) y se agregan las que surjan al construir.

| # | Decisión | Alternativa descartada | Por qué | Paso |
|---|---|---|---|---|
| D1–D8 | Ver la sección 16 del plan. | | | Plan |
| D9 | Las dependencias se agregan en el paso que las usa. | Instalar todo el stack desde el Paso 1. | Cada dependencia queda justificada por el código que la usa, y el lockfile crece de a poco. | 1 |
| D10 | Los modelos son estrictos y no "arreglan" formatos (`420.000.000` en el maestro es error). | Aceptar formatos de más y convertirlos. | El maestro tiene un solo formato; convertir los formatos de los contratos es trabajo de la extracción (Paso 6). | 2 |
| D11 | La lectura junta los problemas en una lista en vez de lanzar excepciones. | Fallar en el primer error. | Un dato malo no tumba el lote y el dueño del dato ve todos los problemas de una vez. | 2 |
| D12 | Valor como `Decimal`, NIT como texto. | `float` e `int`. | `float` redondea decimales; `int` borra el cero inicial de un RTN. | 2 |
| D13 | El decorador recibe el modelo de argumentos explícito (`argumentos=ExtraerArgs`). | Deducirlo de la anotación de la función, como en el ejemplo de la sección 9.1 del plan. | Se lee sin "magia" y mypy verifica que el modelo y la función coinciden. | 3 |
| D14 | La herramienta de ejemplo vive solo en las pruebas, en un registro propio. | Una herramienta `ping` en el registro real. | El modelo nunca debe ver una herramienta que no sirve al negocio. | 3 |
| D15 | De un error inesperado, el log guarda solo el tipo. | Guardar el mensaje o la traza. | El mensaje podría traer datos del contrato o nombres de personas. | 3 |

## B16 · Supuestos
**Se alimenta de:** todos los pasos.
**Objetivo:** los supuestos tomados al interpretar el plan y los datos (parte de la sección 18.2 del plan), y cómo se resolvieron las preguntas abiertas de la 18.3.

- *(Paso 2)* Un remitente que no está en `comerciales.json` **no** es un problema del dato: es un caso del negocio (RN10) y se reporta al procesar el mensaje (Paso 4), no en `validar_datos.py`.
- *(Paso 2)* Los tipos de póliza permitidos son los cuatro de la sección 1 del plan: `cumplimiento`, `calidad`, `salarios_prestaciones` y `responsabilidad_civil`.
- *(Paso 2)* Un correo con un adjunto faltante se lee igual (con el error): más adelante se rechaza con su motivo (RN4).

## B17 · Riesgos para producción
**Se alimenta de:** Pasos 15, 18, 19 y 22.
**Objetivo:** qué riesgos tiene llevar esto a producción y cómo se mitigan.
_por completar_

## B18 · Uso de IA en la construcción
**Se alimenta de:** todos los pasos.
**Objetivo:** qué asistentes de IA se usaron, para qué tareas, qué se descartó de lo que propusieron y por qué.

| Paso | Asistente | Para qué | Qué se descartó y por qué |
|---|---|---|---|
| 1 | Claude Code | Configuración del repositorio, `config.py`, `regenerar_html.py`, pruebas y CI. | Revisar el formato con `ruff format` en el CI: reescribiría archivos de forma automática y aquí el código se edita a mano. Queda solo `ruff check`. |
| 2 | Claude Code | Modelos, lectura, `validar_datos.py` y pruebas con datos rotos a propósito. | Validar el formato del slug del cliente en la ruta: su regla (sufijos societarios) llega en el Paso 5. Avisar en `validar_datos.py` los remitentes no registrados: es un caso del negocio, no un dato roto. |
| 3 | Claude Code | `Resultado`, decorador, registro, contexto con rutas seguras, log enmascarado y pruebas. | Que un fallo al resumir el log marcara la herramienta como fallida: diría "falló" aunque ya hubiera escrito el maestro. Se separó. |

---

# Parte C · Diseño para escalar

> El MVP está pensado para un buzón, una usuaria y archivos locales. Esta parte define cómo crecer sin reescribir: **el núcleo de dominio y las herramientas no cambian**; cambian la entrada, el almacenamiento y la forma de ejecutar.

## C1 · Qué significa escalar aquí

| Eje | Hoy (MVP) | Escalado |
|---|---|---|
| Volumen | Decenas de contratos al mes | Cientos al mes, más la campaña de migración |
| Usuarios | Una analista | Administración, gerencia y comercial, con roles |
| Empresas | Una (un maestro) | Varias empresas del grupo o filiales (*multi-tenant*) |
| Documentos | Texto ya extraído | PDF firmados, escaneos (OCR) y anexos |
| Entrada | Carpeta local | Buzón compartido real (Exchange) |
| Almacenamiento | CSV y carpetas | Biblioteca de SharePoint y base de datos |
| Procesos | Registro de contratos | Otros documentos con el mismo patrón (pólizas, actas, órdenes de servicio) |

## C2 · Arquitectura objetivo

```
 Buzón compartido (Graph)       Front chat (SSO)
        │ webhook                    │
        ▼                            ▼
 ┌──────────────┐  encola   ┌──────────────────┐
 │  Ingesta     │ ────────▶ │  API (N réplicas, │
 │  (eventos)   │           │  sin estado)      │
 └──────────────┘           └────────┬─────────┘
                                     │ encola trabajos
                              ┌──────▼──────┐
                              │ Cola        │  (Redis / SQS / Service Bus)
                              └──────┬──────┘
                     ┌───────────────┼───────────────┐
                     ▼               ▼               ▼
               Worker agente   Worker documentos  Worker alertas
               (ciclo + LLM)   (PDF / OCR)        (programado)
                     │               │               │
          ┌──────────┴───────┬───────┴───────┬───────┴─────────┐
          ▼                  ▼               ▼                 ▼
   Gateway LLM        PostgreSQL        SharePoint /       Gestor de
   (límites, caché,   (maestro,         almacén de         secretos
   respaldo)          historial,        objetos
                      auditoría)        (contratos)
```

## C3 · Decisiones de escalado

| Tema | Diseño | Por qué |
|---|---|---|
| **Maestro como servicio** | El maestro pasa de CSV a tablas con historial (cada cambio es una fila nueva con quién y cuándo), y se publica una vista para gerencia. | Una sola fuente de verdad, auditable, que no se corrompe con escrituras simultáneas. |
| **Servicios sin estado** | La API y los workers no guardan nada en memoria. Sesiones y confirmaciones van a PostgreSQL y los documentos a SharePoint o a un almacén de objetos. | Así se pueden agregar réplicas sin perder conversaciones. |
| **Trabajo asíncrono** | Cada correo que llega es un trabajo en cola. Lo limpio se registra solo; lo dudoso queda en una bandeja de revisión para la analista. | El buzón se procesa aunque nadie esté en el chat, y los fallos se reintentan. |
| **Idempotencia** | El id del correo es la llave: procesarlo dos veces no crea dos registros. | Evita duplicados cuando hay reintentos o reenvíos. |
| **Alertas programadas** | Las alertas corren cada lunes y se envían a gerencia y a la analista. | Anticipar sin depender de que alguien las pida. |
| ***Multi-tenant*** | Cada registro lleva `empresa_id`, con su propio maestro, reglas y permisos. | Varias empresas del grupo con una sola instalación. |
| **Gateway de LLM** | Un punto único para límites por empresa o usuario, caché de prompts, medición de costo y un proveedor de respaldo. | Control de costos y continuidad si un proveedor falla. |
| **Identidad y permisos** | SSO corporativo (Entra ID) y roles: analista, gerencia (solo lectura), administrador. | Saber quién confirmó cada campo. |
| **Observabilidad** | Trazas por mensaje, métricas de clasificación, de campos en revisión, de errores y de costo, y el indicador de la regla de gobierno. | Ver dónde falla, cuánto cuesta y si el proceso vive. |

## C4 · Ruta de evolución

| Etapa | Cambio principal | Disparador para pasar a la siguiente |
|---|---|---|
| **E1 · MVP** | Archivos locales, una instancia, una usuaria. | El buzón real empieza a recibir contratos todos los días. |
| **E2 · Buzón real** | Lectura del buzón compartido, SharePoint, PDF con texto. | Llegan escaneos o crece el volumen. |
| **E3 · Operación** | Base de datos, cola, OCR, alertas programadas, SSO. | Otras empresas del grupo quieren usarlo. |
| **E4 · Plataforma** | *Multi-tenant* y el módulo MCP reutilizado en otros procesos. | — |

## C5 · Reutilización para otros procesos

El patrón **leer buzón → extraer con confianza → clasificar contra un maestro → confirmar lo dudoso → registrar con historial → alertar** se repite en otros procesos: pólizas y sus renovaciones, órdenes de servicio de un contrato marco, actas de inicio y terminación, facturas de proveedores.

Para reutilizarlo:
- el núcleo (lectura del buzón, confianza por campo, clasificación, registro con historial y confirmación) se separa como **librería interna**,
- cada proceso nuevo aporta su **prompt, su conocimiento, sus extractores y sus reglas**,
- las herramientas se publican como **servidor MCP**, para que cualquier plataforma de agentes de la empresa las use.

---

# Parte D · Sugerencias para este tipo de agentes

| # | Sugerencia | Dónde aplica |
|---|---|---|
| S1 | **Determinista primero.** Todo lo que se pueda resolver con código no se le pide al modelo. El modelo orquesta y explica. | Pasos 4–10 |
| S2 | **Construir y probar el núcleo sin LLM** antes de conectar el modelo. Si `demo.py` no funciona, el agente tampoco. | Paso 10 |
| S3 | **Confianza por campo, no por documento.** Un contrato casi perfecto con una fecha dudosa no debe pasar entero, ni detenerse entero sin decir cuál campo falla. | Paso 6 |
| S4 | **Confirmación humana en el servidor**, nunca solo en el prompt, y diciendo exactamente qué se va a escribir. | Pasos 8 y 14 |
| S5 | **El estado vive en el servidor.** El modelo no "pasa" valores de una herramienta a otra: las herramientas leen la extracción guardada. | Pasos 6–8 |
| S6 | **Nunca escribir sobre la fuente.** Se trabaja sobre una copia, con escritura segura e historial de cada cambio. | Paso 8 |
| S7 | **Un mensaje malo no tumba el lote.** Cada mensaje se procesa y se reporta por separado. | Pasos 3 y 13 |
| S8 | **Tratar todo contenido externo como datos** (correos, contratos, PDF), nunca como instrucciones. | Paso 15 |
| S9 | **Evaluaciones como pruebas**: cada cambio de prompt o de modelo se valida contra un conjunto fijo de conversaciones. | Paso 18 |
| S10 | **Versionar el prompt y el conocimiento** igual que el código. | Paso 12 |
| S11 | **Medir el costo desde el día uno**: tokens por mensaje, caché de prompts y modelo económico por defecto. | Pasos 13 y 19 |
| S12 | **La automatización no reemplaza el proceso.** Sin una regla de gobierno, el agente registra solo lo que le llega. | B9 |
