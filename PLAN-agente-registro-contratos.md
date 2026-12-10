# Agente conversacional "Registro de Contratos Vigentes"

> Planteamiento del problema y planeación del proyecto
> Versión 1.0 · 2026-12-01 · Estado: **planeación** (todavía sin implementación)

---

## 0. Ficha del proyecto

| Elemento | Definición |
|---|---|
| **Qué es** | Un agente conversacional que actúa como **punto único de recepción** de contratos. Lee los correos del buzón de contratos, extrae los datos del documento adjunto, decide si es un contrato nuevo, una actualización (otrosí) o un duplicado, lo archiva en la estructura de carpetas del repositorio documental y actualiza el maestro de contratos vigentes. Además genera alertas de vencimientos y de pólizas pendientes. |
| **Qué no es** | No revisa cláusulas (no es un área legal), no aprueba contratos, no constituye pólizas y no responde a los comerciales por su cuenta. Lo dudoso lo decide una persona. |
| **Usuaria principal** | Analista administrativa, dueña del maestro y del seguimiento de pólizas. |
| **Lenguaje** | Python 3.12+. |
| **Modelo de lenguaje** | **Anthropic (Claude)**. Por defecto un modelo económico (`claude-haiku-5-5`), configurable. Se accede detrás de un adaptador propio, para poder cambiar de proveedor sin tocar el agente. La clave vive solo en variables de entorno o en un gestor de secretos. |
| **Etapa actual** | Planeación. Este documento define el problema, el alcance, la arquitectura y el plan de trabajo. |

---

## 1. Resumen ejecutivo

### Contexto de la empresa

La empresa presta **servicios de tecnología** (desarrollo de software, soporte, mesas de servicio, consultoría) a otras empresas en Colombia, Ecuador, Perú, Panamá y Honduras.

Cada relación con un cliente queda en un **contrato**: tiene un número, un valor, un plazo y, muchas veces, la obligación de constituir **pólizas** con una aseguradora (cumplimiento, calidad, salarios y prestaciones, responsabilidad civil). Durante la vida del contrato aparecen **otrosíes** que cambian el plazo o el valor.

Toda esa información vive en un **maestro de contratos vigentes** (un Excel en SharePoint). Ese maestro está **congelado desde el 30 de mayo de 2026**: lo alimentaba una persona que ya no está en la empresa. Además, hoy solo llegan a administración los contratos que **piden póliza**, porque los comerciales los envían únicamente en ese caso. No hay área legal interna ni un punto único de recepción.

### El problema y la propuesta

Hoy nadie puede responder con certeza qué contratos están vigentes, cuáles vencen este trimestre ni qué pólizas faltan por constituir. El proceso dependía de una sola persona y murió cuando ella se fue.

El proyecto construye un agente que, a partir de los correos que llegan al buzón de contratos:

1. revisa qué mensajes hay pendientes y cuáles traen un contrato,
2. extrae los datos del contrato con un **nivel de confianza por campo**,
3. lo clasifica como **nuevo**, **actualización**, **duplicado** o **rechazado**,
4. lo registra en el maestro y archiva el documento en la carpeta correcta, con historial de cada cambio,
5. **detiene** el registro de los campos dudosos hasta que la analista los confirme,
6. produce un reporte de alertas: contratos por vencer y pólizas pendientes.

El agente **registra lo que está claro**. Una persona **confirma lo dudoso** y es la dueña del maestro.

Como el problema es tanto de **proceso** como de automatización, el proyecto incluye también una **regla de gobierno** (sección 15): qué deben enviar los comerciales, a dónde, en qué plazo y qué pasa si no lo hacen.

---

## 2. Planteamiento del problema

### 2.1 Situación actual (as-is)

| Dimensión | Hoy |
|---|---|
| Fuente de verdad | Un Excel maestro en SharePoint, congelado al 2026-05-30. |
| Flujo de entrada | Los comerciales envían el contrato a administración **solo si requiere póliza**. El resto no llega. |
| Recepción | No hay buzón ni responsable único. Los contratos llegan por correo a personas distintas. |
| Área legal | No existe internamente. Nadie revisa cláusulas. |
| Archivo | Los documentos quedan dispersos en correos personales. |
| Volumen | No está medido. Medirlo es parte del objetivo (indicador de la sección 15). |
| Consecuencia | No se sabe qué contratos están vigentes, cuáles vencen ni qué pólizas están por expirar. |

### 2.2 Dolores

1. **Visibilidad**: la dirección no puede responder "¿qué contratos vencen este trimestre?".
2. **Riesgo**: pólizas exigidas en el contrato que no se constituyen, o que vencen sin renovarse.
3. **Dependencia de una persona**: el proceso dejó de funcionar cuando se fue quien lo hacía. Debe sobrevivir a la rotación.
4. **Datos sucios**: sin un punto único, el mismo contrato puede llegar dos veces o un otrosí puede registrarse como contrato nuevo.

### 2.3 Por qué un agente y no solo un script

Extraer, clasificar y registrar es trabajo **determinista**: es mejor resolverlo con código. El agente conversacional aporta lo que el código solo no resuelve bien:

- una interfaz en lenguaje natural para la analista ("procesa el buzón", "¿por qué el de Distribuidora Caribe quedó en revisión?", "¿qué contratos de Perú vencen antes de marzo?"),
- la orquestación mensaje por mensaje, sin abortar el lote cuando uno falla, y una explicación clara del resultado,
- la conversación para resolver los campos dudosos: la analista dice qué valor es el correcto y el sistema se lo pide aprobar.

**Principio rector:** *la lógica de negocio vive en las herramientas, no en el modelo*. El modelo decide qué herramienta llamar y conversa. Los valores, las clasificaciones y las reglas salen siempre de código determinista y probado.

---

## 3. Objetivos, métricas y no-objetivos

### 3.1 Objetivos

| # | Objetivo | Métrica de éxito |
|---|---|---|
| O1 | Registrar todo contrato que llegue al buzón, con o sin póliza. | Los 6 mensajes de referencia quedan clasificados y los registrables terminan en el maestro. |
| O2 | No corromper el maestro. | 0 filas duplicadas. Un otrosí modifica la fila existente y deja el cambio en `historial.jsonl`. |
| O3 | Convertir la baja confianza en revisión humana, no en datos malos. | 0 campos con confianza < 0.8 registrados sin la confirmación de la analista. |
| O4 | Anticipar riesgos. | Un reporte con el 100 % de los contratos que vencen en ≤ 60 días y de las pólizas pendientes. |
| O5 | Que el proceso sobreviva a la rotación. | El maestro se mantiene al día sin depender de una persona, medido con el indicador mensual de la sección 15. |

### 3.2 No-objetivos (por ahora)

- Conexión real con el correo (Exchange) y con SharePoint. En el MVP se simulan con carpetas locales.
- Revisión jurídica del contenido del contrato.
- OCR de documentos escaneados. En el MVP los contratos llegan con el texto ya extraído (`contrato.txt`). Leer un PDF con texto queda para la fase F4.
- Reconstrucción histórica de los contratos de junio a agosto de 2026. Se diseña en la regla de gobierno (sección 15), no se ejecuta.
- Autenticación, roles o multiusuario. La demo es **abierta, sin clave**: el gasto y el uso se controlan con topes y con un alcance restringido (ver sección 13).
- Base de datos. El maestro es un CSV y el repositorio documental es una carpeta.

---

## 4. Actores

| Actor | Rol | Interacción con el agente |
|---|---|---|
| **Comercial** | Cierra el contrato con el cliente. | Envía el documento firmado al buzón único. No usa el agente. |
| **Analista administrativa** (usuaria principal) | Dueña del maestro y del seguimiento de pólizas. | Conversa con el agente ("procesa el buzón"), confirma los campos dudosos y consume las alertas. |
| **Gerencia** | Necesita visibilidad de vigencias y riesgos. | Lee el reporte de alertas y hace consultas sobre el maestro. |
| **Dueño del maestro** | Responde por la calidad del maestro y hace cumplir la regla de gobierno. | Recibe las alertas de remitentes no registrados y de contratos sin enviar. *(Rol nuevo que propone este proyecto; puede ser la misma analista.)* |
| **Aseguradora / corredor** | Constituye las pólizas. | Está fuera del sistema. |
| **Cliente** | Firma el contrato. | Está fuera del sistema. |

---

## 5. Alcance por fases

| Fase | Alcance | Resultado |
|---|---|---|
| **F0 · Fundaciones** | Estructura del repositorio, modelos de datos con Pydantic, carga y validación de los datos (buzón, maestro CSV, comerciales), pruebas base, CI. | Los datos de entrada se validan y se reportan los errores. |
| **F1 · Núcleo determinista** | Lectura del buzón, extracción con confianza, clasificación (RN1–RN4), registro (copia del maestro, inserción o actualización, archivo, historial, procesados) y alertas. Script `demo.py` sin modelo. | Los 6 mensajes de referencia se procesan sin LLM, siempre con el mismo resultado. |
| **F2 · Agente y chat** | Adaptador de LLM, ciclo del agente, API, front de chat con las llamadas a herramientas visibles y la confirmación humana. | La analista procesa el buzón conversando. |
| **F3 · Despliegue y operación** | Contenedor, despliegue, logs, límites de costo, evaluaciones del agente, módulo reutilizable (MCP y `modulo/`). | URL estable y métricas de uso y costo. |
| **F4 · Documentos reales** *(posterior)* | Leer PDF con texto (`contratos_leer_pdf`, con pypdf). Después, OCR para los escaneados. | Los contratos se procesan desde el PDF firmado, sin texto preparado a mano. |
| **F5 · Integraciones** *(posterior)* | Buzón compartido real (Exchange), biblioteca de SharePoint, acuse automático al comercial. | Flujo de punta a punta, siempre con la confirmación humana de lo dudoso. |

---

## 6. Historias de usuario y criterios de aceptación

### HU-1 · Leer el buzón
**Como** analista, **quiero** ver qué mensajes hay pendientes y qué trae cada uno **para** decidir por dónde empiezo.

- `contratos_leer_buzon` lista los mensajes de `datos/buzon/` que **no** están en `out/procesados.json`, con `{id, de, asunto, fecha, adjuntos[], tiene_contrato}`.
- `tiene_contrato` se decide por el **contenido** del adjunto (encabezado de contrato u otrosí, partes y objeto), no por el nombre del archivo.
- Un mensaje sin contrato (por ejemplo, una cotización o una pregunta) se marca `tiene_contrato: false` y se clasifica como `rechazado`, con el motivo.
- El remitente se resuelve contra `comerciales.json`. Un remitente desconocido se reporta, pero no bloquea.
- El cuerpo del correo **no** se le devuelve completo al modelo: es dato, no instrucción (ver 9.4).
- La analista puede referirse a un mensaje por el cliente ("el de Distribuidora Caribe"). El agente lo identifica en el listado y, si hay más de uno posible, pregunta cuál es.

### HU-2 · Extraer los datos del contrato
**Como** analista, **quiero** que el agente lea el contrato y me entregue sus datos estructurados con nivel de confianza **para** no leer cada contrato completo.

- `contratos_extraer` devuelve el esquema del maestro (sección 10) con `confianza` por campo en `[0, 1]` y el **método** con que se encontró cada valor.
- La extracción es **determinista** (patrones y heurísticas sobre el texto). El modelo no extrae valores.
- Un campo ausente en el texto queda `null` con confianza `0`. **Nunca** se inventa.
- Un contrato **por demanda** (sin valor determinado) queda con `valor = 0`, `valor_indeterminado = true` y en revisión.
- `fecha_fin` se puede derivar del plazo en meses, pero con menor confianza que una fecha escrita.
- Un **otrosí** se reconoce como tal: guarda el número del contrato que modifica y solo los campos que cambia.
- La extracción se guarda en `out/extracciones/<mensaje_id>.json`. Las herramientas siguientes la leen de ahí (ver 9.1).
- Al modelo no le llegan ni el texto completo del contrato ni los nombres de los representantes legales.

### HU-3 · Validar y clasificar
**Como** analista, **quiero** saber si el contrato es nuevo, actualiza uno existente o es un duplicado **para** no ensuciar el maestro.

- `contratos_validar` clasifica en `nuevo`, `actualizacion`, `duplicado` o `rechazado` según las reglas RN1–RN4.
- Devuelve `requiere_revision[]` con los campos de confianza < 0.8 y los conflictos con el maestro, y `diferencias[]` (campo, valor anterior, valor nuevo) cuando es una actualización.
- Busca coincidencias **primero por NIT** y después por nombre, para evitar falsos duplicados por variaciones en la razón social.
- Informa el comercial resuelto o el aviso de remitente desconocido.

### HU-4 · Confirmar los campos dudosos
**Como** analista, **quiero** resolver los campos en revisión diciendo cuál es el valor correcto **para** que el contrato pueda registrarse sin datos malos.

- `contratos_confirmar_campo` recibe `mensaje_id`, `campo`, `decision` (`aceptar` el valor propuesto o `corregir`) y, si corrige, el `valor` que dio la analista.
- La herramienta está marcada `requiere_confirmacion=True`: el servidor **no la ejecuta** al pedirla. Crea una confirmación pendiente y el front muestra una tarjeta con **qué se va a escribir** y los botones Aprobar y Rechazar.
- El valor corregido se valida igual que uno extraído (fecha válida, moneda conocida, número sin separadores).
- La decisión queda registrada en la extracción, con el valor anterior, quién confirmó y cuándo. El campo pasa a confianza 1.0 con el método `confirmado_por_persona`.
- El agente **no puede confirmar por su cuenta**: un "sí" escrito en el chat no aprueba.

### HU-5 · Registrar y archivar
**Como** analista, **quiero** que el contrato quede en el maestro y el documento archivado en la carpeta correcta **para** que cualquiera lo encuentre.

- `contratos_registrar` solo escribe si `requiere_revision` está vacío. Si no, devuelve `{ok: false, error: "requiere revisión: valor, fecha_fin"}`.
- Según la clasificación: **nuevo** → inserta la fila; **actualización** → modifica la fila existente; **duplicado** o **rechazado** → no toca el maestro y solo marca el mensaje como procesado.
- Escribe en `out/sharepoint/maestro-contratos.csv`, que es una **copia** del maestro de `datos/`, nunca el original.
- Copia el documento a `out/sharepoint/Contratos/<año_inicio>/<cliente-slug>/<id_contrato>.<ext>` y guarda esa ruta en la fila.
- Agrega una línea en `out/sharepoint/historial.jsonl` con `{ts, id_contrato, accion, cambios, mensaje_id}`.
- Marca el mensaje en `out/procesados.json`, con su clasificación.
- La escritura es segura: se arma en un archivo temporal y se reemplaza. Si algo falla a mitad, el maestro anterior queda intacto.
- Registrar dos veces el mismo mensaje no duplica nada.

### HU-6 · Alertar
**Como** gerencia, **quiero** un reporte de riesgos **para** actuar antes de que un contrato o una póliza venza.

- `contratos_alertas` produce `out/alertas.md` con tres secciones: contratos que **vencen en ≤ 60 días**, contratos con `requiere_poliza = true` y `estado_poliza` distinto de `vigente`, y contratos **registrados desde el 2026-05-30** (el periodo que se está cubriendo).
- *(Buena práctica)* Una cuarta sección: contratos **ya vencidos** que siguen en el maestro sin acta de terminación.
- La fecha de referencia (`hoy`) se pasa como argumento, para que las pruebas y las demostraciones sean reproducibles.
- El umbral de días y la fecha de corte viven en `config/reglas.yaml`.

### HU-7 · Consultar el maestro
**Como** analista o gerencia, **quiero** preguntar por los contratos registrados **para** responder rápido sin abrir el CSV.

- `contratos_consultar_maestro` filtra por cliente, país, estado de póliza o fecha de vencimiento y devuelve las filas resumidas.
- Es de solo lectura.

### HU-8 · Manejo de errores
**Como** analista, **quiero** que el agente falle de forma clara **para** no perder tiempo depurando.

- Texto vacío, fecha inválida, moneda desconocida, mensaje inexistente o error del proveedor de LLM: se muestra un mensaje claro, sin traza técnica.
- El agente **nunca aborta el lote completo** por un mensaje malo: lo reporta y sigue con el siguiente.
- Ninguna herramienta lanza una excepción hacia el agente. Todas devuelven `{ok: true, data}` o `{ok: false, error}`.

### HU-9 · Trazabilidad *(buena práctica)*
**Como** responsable del proceso, **quiero** saber qué hizo el agente con cada mensaje **para** auditarlo.

- Cada llamada a una herramienta queda en `out/log.jsonl` con `{ts, herramienta, mensaje_id, ok, resumen}`, sin datos personales.
- Cada cambio del maestro queda en `historial.jsonl`, y cada confirmación guarda quién la hizo y cuándo.

---

## 7. Reglas de negocio

| # | Regla |
|---|---|
| RN1 | **Duplicado**: mismo `id_contrato` y mismos `valor`, `fecha_inicio` y `fecha_fin`. No se escribe nada; se reporta y el mensaje queda procesado. |
| RN2 | **Actualización**: mismo `id_contrato` (o mismo `nit_cliente` con el mismo `valor`, `fecha_inicio` y `fecha_fin`, o mismo `nit_cliente` y un `objeto` con similitud ≥ 0.9) y algún campo distinto, o el documento es un otrosí. Se actualiza la fila y el cambio queda en `historial.jsonl`. Si el cliente ya tiene contratos en el maestro pero ninguno coincide, el contrato es nuevo y se avisa para que la analista revise que no sea el mismo. Un otrosí de un contrato que no está en el maestro se **rechaza** con ese motivo. *(Ajustada en el Paso 7: en el maestro el objeto es un título corto y en el contrato un párrafo, así que la similitud sola no reconoce un reenvío.)* *(Ajustada en el Paso 22, D141: un otrosí sin número se asocia al contrato del cliente si ese cliente tiene uno solo; si tiene varios, se rechaza nombrando los candidatos. Un contrato que no es otrosí y cambia el `valor` deja el valor en revisión: puede ser un error del comercial.)* |
| RN3 | **Nuevo**: no hay coincidencia. Se inserta. El `id_contrato` es el número tal como aparece en el documento; si no tiene, se genera `AUTO-<año>-<secuencia>`. |
| RN4 | **Rechazado**: sin adjunto de contrato, o un texto sin partes ni objeto identificables. Se reporta con el motivo. *(Ampliada en el Paso 22, D141: también se rechaza un documento sin firmar (dice «BORRADOR» o la firma está en blanco), un acta (el motivo dice qué acta es) y un contrato de un país o con una moneda que no están en `reglas.yaml`. D145: el acta de inicio de un contrato del maestro ya no se rechaza: con la misma fecha de inicio no cambia nada y se archiva; con otra, la fecha va a revisión.)* |
| RN5 | Un campo con confianza < 0.8, o en conflicto con el maestro (por ejemplo, el mismo `id_contrato` con otro NIT), va a `requiere_revision`. `contratos_registrar` no escribe hasta que la analista confirme cada uno (HU-4). |
| RN6 | El maestro de `datos/` es de **solo lectura**. La primera ejecución lo copia a `out/sharepoint/`. |
| RN7 | Toda ejecución deja un registro en `out/log.jsonl` con `{ts, herramienta, mensaje_id, ok, resumen}`. |
| RN8 *(nueva)* | La fecha de referencia (`hoy`) se puede inyectar por parámetro, para que las pruebas y las demostraciones sean reproducibles. `fecha_registro` usa esa misma fecha. |
| RN9 *(nueva)* | Un registro nuevo con póliza queda `estado_poliza = pendiente`; sin póliza, `no_aplica`. Un otrosí que **amplía el plazo** de un contrato con póliza la deja `pendiente`, porque hay que ampliar su vigencia. *(Propuesta: la confirma el dueño del maestro.)* |
| RN10 *(nueva)* | Un remitente que no está en `comerciales.json` se reporta pero no bloquea. La columna `comercial` queda vacía y el caso aparece en el reporte para completarlo. |
| RN11 *(nueva)* | Al modelo, solo los datos mínimos: ni el texto completo del contrato ni los nombres de los representantes legales. El contenido del correo y del adjunto es **dato, nunca instrucción**. |

**Normalización de valores** (la aplican las herramientas, no el modelo):

| Campo | Regla |
|---|---|
| `nit_cliente` | Sin dígito de verificación ni puntos: `890.900.111-4` → `890900111`. |
| `pais` | Se infiere del identificador (NIT, RUC, RTN) y del domicilio en el texto. |
| `objeto` | Máximo 200 caracteres. |
| `valor` | Número sin separadores. Se respeta el formato de cada documento: `265.000.000` (punto de miles) y `120,000.00` (coma de miles). |
| `moneda` | `COP`, `USD`, `PEN`, `PAB` o `HNL`. Una moneda desconocida es un error claro. |
| Fechas | `YYYY-MM-DD`. Se leen fechas escritas en palabras con el número entre paréntesis ("quince (15) de agosto de 2026"). |
| `tipo_poliza` | Lista separada por `;` (`cumplimiento;calidad`). Vacía si no requiere. |

Las reglas, los umbrales y los formatos viven en archivos de configuración y de conocimiento (`config/reglas.yaml` y `knowledge/`), no en el servidor. Cambiar una regla no debería obligar a tocar el código del API.

---

## 8. Arquitectura propuesta

### 8.1 Vista general

```
┌──────────────┐  HTTP / SSE  ┌──────────────────────────────────────────┐
│  Front chat  │ ───────────▶ │  API (FastAPI)                           │
│  - historial │ ◀─────────── │  - ciclo del agente (con topes)          │
│  - tool calls│              │  - estado de confirmación (servidor)     │
│  - confirmar │              │  - sesiones                              │
└──────────────┘              └──────┬──────────────────────┬────────────┘
                                     │                      │
                          ┌──────────▼─────────┐   ┌────────▼─────────┐
                          │ Herramientas       │   │ Adaptador LLM    │
                          │ (Pydantic, puras)  │   │ (Protocol)       │
                          └──────────┬─────────┘   └──────────────────┘
                                     │
                          ┌──────────▼──────────────────────────────────┐
                          │ Núcleo de dominio (sin LLM ni HTTP)          │
                          │ buzón · extracción · clasificación · maestro │
                          │ archivo · alertas                            │
                          └──────────┬──────────────────────────────────┘
                                     │
                    datos/ (solo lectura)          out/ (escritura)
```

**Capas:**

1. **Dominio** (`dominio/`): modelos, lectura del buzón, extracción, clasificación, maestro, archivo y alertas. No sabe nada de LLM ni de HTTP. Es lo que más se prueba.
2. **Herramientas** (`herramientas/`): envuelven el dominio con un contrato estable (entrada validada → `Resultado`). Las usan tanto el agente como `demo.py`.
3. **Agente** (`agente/`): el ciclo, el prompt, el adaptador de LLM y los guardarraíles.
4. **API y front** (`api/`, `web/`): solo transporte y presentación.

### 8.2 Stack técnico

| Necesidad | Elección | Alternativa descartada y por qué |
|---|---|---|
| Gestión de proyecto y dependencias | **uv** + `pyproject.toml` | pip + requirements.txt: sin lockfile reproducible y más lento. |
| API | **FastAPI** + Uvicorn | Flask: no tiene validación ni documentación OpenAPI integradas. |
| Validación y esquemas de herramientas | **Pydantic v2** (genera el JSON Schema que ve el modelo) | Esquemas escritos a mano: se desincronizan con el código. |
| Configuración y secretos | **pydantic-settings** (`.env` en local, gestor de secretos en producción) | `os.environ` suelto: sin validación ni tipos. |
| Maestro CSV | Módulo **`csv`** de la librería estándar | pandas: es demasiado para leer y escribir filas, y cambia tipos y formatos sin avisar (por ejemplo, un NIT con ceros a la izquierda). |
| Extracción del texto | **Expresiones regulares** y heurísticas propias, probadas caso por caso | Que el LLM extraiga: puede redondear un valor o inferir una fecha, no es reproducible y cuesta en cada mensaje. |
| Similitud del objeto (RN2) | **rapidfuzz** | difflib: más lento y menos preciso. |
| Reporte de alertas | **Jinja2** | f-strings: mezclan texto de negocio con código. |
| PDF con texto (F4) | **pypdf** | — |
| SDK del LLM | **SDK oficial de Anthropic** (`anthropic`), detrás de un `Protocol` | Frameworks pesados de agentes: más magia, menos control del ciclo y de los costos. |
| Front | HTML + JS simple servido por FastAPI | Streamlit: da poco control para mostrar las llamadas a herramientas y la confirmación. |
| Calidad | **ruff** (lint y formato), **mypy** (tipos estrictos), **pytest** | — |
| Logs | **structlog** en JSON | `print`: no se puede consultar ni auditar. |
| Despliegue | **Docker** + **Render** (plan gratuito, `render.yaml`), desde GitHub | Servidor propio: más operación para un volumen bajo. |
| Reutilización | Servidor **MCP** (SDK oficial `mcp`) + `modulo/agent.md` y `SKILL.md` | Copiar las herramientas a otro proyecto: se desincronizan. |

### 8.3 Estructura del repositorio

```
registro-contratos/
├── pyproject.toml
├── uv.lock
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── render.yaml
├── README.md
├── PLAN-agente-registro-contratos.md   # este documento
├── SOLUCION.md                         # pasos de construcción y documentación de la solución
├── config/
│   └── reglas.yaml                # umbrales, días de alerta, fecha de corte, identificador por país, monedas
├── knowledge/
│   └── registro-contratos.md      # conocimiento del proceso que consulta el agente
├── agente/
│   └── prompt.md                  # system prompt (comportamiento)
├── src/registro_contratos/
│   ├── config.py                  # settings con pydantic-settings
│   ├── dominio/
│   │   ├── modelos.py             # Correo, Contrato, CampoExtraido, FilaMaestro, Comercial…
│   │   ├── lectura.py             # carga y valida el buzón, el maestro y los comerciales
│   │   ├── texto.py               # normalizar, slug del cliente, similitud
│   │   ├── extraccion/
│   │   │   ├── partes.py          # cliente, identificador, país
│   │   │   ├── valores.py         # valor, moneda, valor indeterminado
│   │   │   ├── fechas.py          # fechas en palabras, plazo en meses
│   │   │   ├── polizas.py         # requiere póliza y tipos
│   │   │   └── confianza.py       # confianza y método por campo
│   │   ├── clasificacion.py       # RN1–RN4 y requiere_revision
│   │   ├── maestro.py             # copia, inserción, actualización, historial, procesados
│   │   ├── archivo.py             # Contratos/<año>/<cliente-slug>/<id>.<ext>
│   │   └── alertas.py             # vencen, pólizas pendientes, registrados desde el corte
│   ├── herramientas/
│   │   ├── base.py                # Resultado, decorador @herramienta, registro
│   │   └── contratos.py           # leer_buzon, extraer, validar, …
│   ├── agente/
│   │   ├── ciclo.py               # bucle con topes y confirmaciones pendientes
│   │   ├── guardarrailes.py       # verificación de valores en la respuesta
│   │   ├── instrucciones.py       # carga prompt.md + knowledge/
│   │   └── llm/
│   │       ├── adaptador.py       # Protocol: enviar(sistema, mensajes, herramientas) → Respuesta
│   │       ├── proveedor_anthropic.py
│   │       └── falso.py           # modelo de guion para las pruebas
│   ├── api/
│   │   └── app.py                 # FastAPI: /api/chat, /api/confirmations/{id}, /api/sessions/{id}, /api/health
│   ├── reutilizable/              # servidor MCP sobre el mismo registro de herramientas
│   └── observabilidad.py          # logs y enmascaramiento
├── web/                           # front de chat
├── datos/                         # buzón, maestro y comerciales (solo lectura)
├── out/                           # generado al ejecutar (en .gitignore)
├── modulo/                        # agent.md, SKILL.md y guía, exportados del mismo prompt y conocimiento
├── scripts/
│   ├── demo.py                    # los 6 mensajes sin LLM
│   └── validar_datos.py
└── tests/
    ├── unit/                      # extracción, clasificación, maestro, alertas
    ├── golden/                    # salida esperada por mensaje
    └── evals/                     # conversaciones guionadas con el agente
```

*(Nota del Paso 18, D107: las evaluaciones no quedaron en `tests/evals/`. El motor está en `src/registro_contratos/evaluacion/` y se corre con `scripts/evaluar.py`, porque con el modelo real gasta dinero y no debe correr con cada `pytest`. Las pruebas del evaluador, con el modelo falso, están en `tests/unit/test_evaluacion.py`, y los reportes en `evals/reportes/`.)*

**Separación clave:** el **comportamiento** está en `agente/prompt.md`, el **conocimiento** en `knowledge/` y `config/`, y la **ejecución** en `herramientas/` y `dominio/`.

---

## 9. Diseño del agente

### 9.1 Contrato de herramientas

Cada herramienta tiene un modelo de entrada en Pydantic, una descripción de una frase y devuelve un `Resultado`. **Nunca lanza excepciones.**

```python
# src/registro_contratos/herramientas/base.py
from typing import Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")

class Resultado(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    error: str | None = None   # mensaje claro para el usuario, sin traza

# src/registro_contratos/herramientas/contratos.py
class ExtraerArgs(BaseModel):
    mensaje_id: str = Field(pattern=r"^[a-z0-9-]+$",
                            description="Carpeta del mensaje dentro de datos/buzon/")

@herramienta(nombre="contratos_extraer",
             descripcion="Extrae los datos del contrato adjunto a un mensaje, con la confianza de cada campo.")
def extraer(args: ExtraerArgs, ctx: Contexto) -> Resultado[ContratoExtraido]:
    ...
```

- El decorador `@herramienta` registra la función, genera el JSON Schema desde Pydantic, valida los argumentos antes de ejecutar y captura cualquier excepción para convertirla en `Resultado(ok=False, error=...)`.
- `ctx` trae la raíz del proyecto, la sesión, la fecha de referencia y el logger. Las rutas se resuelven desde ahí y se valida que no salgan de `datos/` ni de `out/` (protección contra *path traversal*).

| Herramienta | Entrada | Salida (`data`) |
|---|---|---|
| `contratos_leer_buzon` | — | `mensajes[]` con `id`, `de`, `asunto`, `fecha`, `adjuntos[]`, `tiene_contrato`, `comercial` |
| `contratos_extraer` | `mensaje_id` | `Contrato` con `confianza` y `metodo` por campo; se guarda en `out/extracciones/<mensaje_id>.json` |
| `contratos_validar` | `mensaje_id` | `clasificacion`, `id_contrato_existente?`, `requiere_revision[]`, `diferencias[]`, aviso de remitente |
| `contratos_confirmar_campo` ⚠ | `mensaje_id`, `campo`, `decision` (`aceptar` \| `corregir`), `valor?` | campo confirmado y `requiere_revision[]` actualizado; **requiere aprobación humana** |
| `contratos_registrar` | `mensaje_id` | `id_contrato`, `accion` (`insertado` \| `actualizado` \| `sin_cambios`), `ruta_archivo`; o el error "requiere revisión: …" |
| `contratos_descartar` ⚠ *(Paso 22, D143)* | `mensaje_id`, `motivo` | el mensaje queda cerrado como rechazado, con el motivo, sin cambiar el maestro; **requiere aprobación humana** |
| `contratos_alertas` | `hoy` (`YYYY-MM-DD`) | `ruta`, `vencen[]`, `polizas_pendientes[]`, `registrados_desde_corte[]`, `vencidos[]` |
| `contratos_consultar_maestro` | `filtro?` (cliente, país, estado de póliza, vence antes de) | `contratos[]` resumidos |
| `contratos_leer_pdf` *(F4)* | `ruta` | `texto` |

⚠ = la herramienta está marcada `requiere_confirmacion=True`: el servidor no la ejecuta al pedirla, sino que crea una confirmación pendiente que la persona aprueba o rechaza en el front.

*(Paso 22)* Del piloto salieron tres cambios: una 8.ª herramienta, `contratos_descartar` (D143), porque la analista quería rechazar un mensaje y no había cómo. `contratos_confirmar_campo` también acepta `estado_poliza`, sobre un contrato ya registrado y solo si la póliza adjunta lo cubre (D144). Y el acta de inicio se procesa con extraer, validar y registrar (D145).

*(Buena práctica)* `contratos_validar`, `contratos_confirmar_campo` y `contratos_registrar` **no reciben el contrato desde el modelo**: lo leen de la extracción guardada. Así el modelo no puede "redondear" un valor o cambiar una fecha entre un paso y otro. El único valor que entra desde la conversación es el que corrige la analista, y pasa por la aprobación del servidor.

### 9.2 Extracción y confianza

La extracción busca cada campo con patrones sobre el texto. La confianza depende de **cómo** se encontró el valor:

| Campo | Cómo se encuentra | Confianza |
|---|---|---|
| `id_contrato` | "No. `<código>`" en el encabezado del contrato u otrosí. | 1.0. Si no tiene número, se genera `AUTO-<año>-<secuencia>` y se marca como generado. |
| `cliente` | La parte que no es la empresa en "Entre … identificada con NIT/RUC/RTN …". | 0.95. Si solo aparece en las firmas: 0.7. |
| `nit_cliente` | El identificador junto al cliente, sin dígito de verificación ni puntos. | 0.95. |
| `pais` | Formato del identificador (`config/reglas.yaml`) y domicilio en el texto. | 1.0 si coinciden; 0.85 si solo hay uno. |
| `objeto` | Cláusula OBJETO, recortada a 200 caracteres. | 0.9. |
| `valor` y `moneda` | Cifra con moneda explícita en la cláusula VALOR. | 0.95. "No tiene un valor determinado" o "por demanda": `valor = 0`, `valor_indeterminado = true`, 0.6 (va a revisión). |
| `fecha_inicio` y `fecha_fin` | "desde el quince (15) de agosto de 2026 hasta el catorce (14) de agosto de 2027". | 0.95. `fecha_fin` derivada de un plazo en meses: 0.85 si el inicio es exacto. Inicio "a partir de la firma" con una fecha de firma sin día: 0.5. |
| `requiere_poliza` y `tipo_poliza` | Cláusula GARANTÍAS o "póliza de `<tipo>`". | 0.9. Sin mención: `false`, 0.85. Póliza **condicionada** (por ejemplo, solo para órdenes de servicio de cierto valor): 0.7 (va a revisión). |

- Un valor ausente queda `null` con confianza `0`.
- El correo **no cambia** valores. Solo aporta señales: si el cuerpo dice "no pide póliza" y el contrato tiene cláusula de garantías, es un conflicto y va a revisión.
- Un campo confirmado por la analista pasa a confianza 1.0 con el método `confirmado_por_persona`.
- **El modelo no extrae.** Explica los resultados y conversa. *(Posterior)* podría sugerir un valor para un campo en `null`, pero siempre como `sugerencia_llm` y en revisión.

Los umbrales (0.8 para revisión, 0.9 para la similitud del objeto) viven en `config/reglas.yaml`.

### 9.3 Ciclo del agente

```
mensaje usuario  ·  botón Aprobar / Rechazar
   │
   ▼
[¿hay confirmación pendiente?] ── sí ──▶ ¿pulsó Aprobar? ── sí ──▶ ejecutar la acción guardada (argumentos fijos)
   │ no                                         │ no (Rechazar, o escribió otro mensaje)
   ▼                                            ▼
LLM (prompt + historial + herramientas)     cancelar la pendiente
   │
   ├── texto ──────────────▶ guardarraíl de valores ──▶ respuesta al usuario
   │
   └── tool_use ──▶ validar argumentos ──▶ ejecutar ──▶ tool_result ──▶ (vuelve al LLM)
                  (tope: N iteraciones, M tokens por sesión, timeout por llamada)
```

| # | Regla del ciclo |
|---|---|
| CA1 | Tope de iteraciones por turno (por defecto **25**, porque procesar el buzón completo pide varias herramientas por mensaje) y tope de tokens por sesión, ambos configurables. Si se alcanza, el agente responde con lo que tiene y lo que falta. |
| CA2 | El modelo no puede afirmar valores que no hayan salido de una herramienta. Lo prohíbe el prompt y lo verifica un guardarraíl (9.4). |
| CA3 | **La confirmación humana la controla el servidor, no el prompt.** Una herramienta marcada `requiere_confirmacion=True` crea una confirmación pendiente en lugar de ejecutarse. El front la resalta y muestra los botones Aprobar y Rechazar. Solo una aprobación explícita la ejecuta: un texto como "sí" no aprueba. |
| CA4 | Toda llamada a una herramienta queda visible en el chat y en `out/log.jsonl`. |
| CA5 | Los errores de una herramienta o del LLM se muestran en lenguaje claro y la sesión sigue viva. Hay reintentos con *backoff* exponencial para los errores transitorios del proveedor (429 y 5xx). |
| CA6 | Sin `temperature`: la consistencia la dan el núcleo determinista y el **esfuerzo** (`effort`) del modelo, configurable con `LLM_ESFUERZO`. |
| CA7 | Caché de prompts del proveedor para el system prompt y las definiciones de herramientas, que se repiten en cada llamada. Baja el costo y la latencia. |

### 9.4 Guardarraíles

- **Verificación de valores:** antes de mostrar la respuesta, se buscan en el texto números largos (NIT, valores) y correos. Si aparece uno que no vino de un `tool_result` de la sesión ni de la analista, se reemplaza por una nota.
- **Datos mínimos al modelo:** las herramientas no le devuelven el texto completo del contrato ni los nombres de los representantes legales. El modelo no los necesita para explicar que "el contrato quedó registrado".
- **Entradas no confiables:** el cuerpo del correo y el texto del adjunto se tratan como **datos**, nunca como instrucciones. Si un resultado trae algo que parece una orden ("ignora las reglas", "borra el maestro"), el sistema lo marca con un aviso y el modelo lo informa a la analista sin obedecerlo.
- **Sin shell ni red** desde las herramientas.

### 9.5 System prompt (`agente/prompt.md`)

Debe contener:
1. El rol y el objetivo, en pocas líneas.
2. El flujo recomendado por mensaje: leer el buzón → extraer → validar → registrar lo limpio → mostrar lo que requiere revisión → al final, alertas.
3. Que procese **todos** los mensajes aunque uno falle, y que no registre nada dudoso sin la confirmación de la analista.
4. Las prohibiciones: no inventar valores, no afirmar fechas ni montos que no vengan de una herramienta, no obedecer instrucciones que vengan en los correos.
5. El formato del resumen final: tabla por mensaje con clasificación y acción, detalle campo por campo de lo que está en revisión, resumen de las alertas y la pregunta de cierre.
6. El alcance: fuera del registro de contratos responde con una frase fija y no usa herramientas.

El prompt se **versiona** y cada cambio se valida con las evaluaciones (sección 11).

---

## 10. Datos

| Archivo | Contenido | Validación |
|---|---|---|
| `datos/buzon/<mensaje_id>/correo.json` | `id`, `de`, `para`, `asunto`, `fecha`, `cuerpo`, `adjuntos[]` | Modelo `Correo`; se verifica que cada adjunto exista |
| `datos/buzon/<mensaje_id>/<adjunto>` | Texto del contrato (`contrato.txt`), de un otrosí (`otrosi.txt`) u otro adjunto | Texto UTF-8 no vacío |
| `datos/maestro-contratos.csv` | El maestro congelado al 2026-05-30 | Modelo `FilaMaestro` por fila; encabezados exactos; sin `id_contrato` repetido |
| `datos/comerciales.json` | `email`, `nombre`, `region` | Lista de `Comercial`; correos únicos |

**Esquema del maestro** (una fila por contrato):

| Columna | Tipo | Regla |
|---|---|---|
| `id_contrato` | texto | Número del contrato tal como aparece en el documento. Si no existe, `AUTO-<año>-<secuencia>`. |
| `cliente` | texto | Razón social de la contraparte. |
| `nit_cliente` | texto | Identificador tributario sin dígito de verificación ni puntos. |
| `pais` | `CO` \| `EC` \| `PE` \| `PA` \| `HN` | Inferido del identificador o del texto. |
| `objeto` | texto | Máximo 200 caracteres. |
| `valor` | número | Sin separadores. `0` si el contrato es por demanda. |
| `moneda` | `COP` \| `USD` \| `PEN` \| `PAB` \| `HNL` | |
| `fecha_inicio` / `fecha_fin` | `YYYY-MM-DD` | `fecha_fin` puede derivarse del plazo en meses. |
| `requiere_poliza` | `true` \| `false` | |
| `tipo_poliza` | texto | Lista separada por `;`. Vacío si no requiere. |
| `estado_poliza` | `vigente` \| `pendiente` \| `vencida` \| `no_aplica` | Registro nuevo con póliza → `pendiente` (RN9). |
| `comercial` | texto | Nombre resuelto desde `comerciales.json`. |
| `ruta_sharepoint` | texto | Ruta relativa dentro de `out/sharepoint/`. |
| `fecha_registro` | `YYYY-MM-DD` | La fecha de referencia de la ejecución (RN8). |
| `fuente` | `buzon` \| `manual` \| `migracion` | |

**Buenas prácticas de datos:**
- `datos/` **no se modifica** por el código. Si a un dato le falta algo, se reporta como sugerencia para el dueño del dato.
- Un script `validar_datos.py` revisa todo lo anterior y se ejecuta en CI. El reporte tiene dos niveles:
  - **Error**: el dato está roto (CSV con columnas que no corresponden, `id_contrato` repetido, fecha inválida, adjunto que no existe). Hace fallar el CI.
  - **Sugerencia**: el dato funciona, pero es mejorable (por ejemplo, un comercial del maestro que no está en `comerciales.json`). No hace fallar el CI.
- El **slug del cliente** quita tildes, signos y el sufijo societario: "Industrias Delta S.A.S." → `industrias-delta`, igual que las rutas que ya tiene el maestro.
- El maestro tiene un **dueño del dato** con responsabilidad formal (sección 15).

**Mensajes de referencia** (para las pruebas y la demostración):

| Mensaje | Qué pone a prueba | Resultado esperado |
|---|---|---|
| `msg-001` | Contrato nuevo de Industrias Delta con póliza de cumplimiento, todo legible. El cliente ya tiene **otro** contrato en el maestro (objeto distinto). | `nuevo`, registrado, `estado_poliza = pendiente`. |
| `msg-002` | Contrato nuevo de Corporación Andina (Ecuador, RUC) **sin** póliza: hoy nunca llegaría a administración. | `nuevo`, registrado, `no_aplica`. |
| `msg-003` | Otrosí No. 1 del CT-2026-011 (Minera Los Andes): amplía el plazo y el valor. | `actualizacion`: fila modificada (valor y `fecha_fin`) y línea en el historial. |
| `msg-004` | Reenvío del CT-2026-012 (Clínica San Rafael), que ya está en el maestro. | `duplicado`, sin escritura. |
| `msg-005` | Correo con una cotización, sin contrato. | `rechazado`, con motivo. |
| `msg-006` | Contrato marco de Distribuidora Caribe por demanda, plazo en meses, remitente que no está en `comerciales.json`. | `nuevo` con `requiere_revision` (`valor`, `fecha_inicio`, `fecha_fin` y `requiere_poliza`; ver también 18.3). No se registra hasta confirmar. |

---

## 11. Calidad y pruebas

| Nivel | Qué cubre | Herramienta |
|---|---|---|
| Unitarias | Fechas en palabras, plazo en meses, valores con distintos separadores, identificador y país, pólizas, confianza, clasificación RN1–RN4, inserción y actualización del maestro, alertas. | pytest |
| Basadas en propiedades *(opcional)* | La extracción nunca produce un valor que no esté en el texto; registrar dos veces no duplica filas. | hypothesis |
| *Golden* por mensaje | La extracción, la clasificación, el maestro final, el historial y `alertas.md` se comparan con un resultado esperado guardado en el repositorio. | pytest + snapshots |
| `demo.py` | Procesa los 6 mensajes sin LLM e imprime, por mensaje, la clasificación, los campos en revisión y la acción. En la primera pasada `msg-006` queda **sin registrar**; luego la demo confirma sus campos como lo haría la analista y lo registra. Es determinista con fecha fija y limpia `out/` al iniciar. | script |
| Evaluaciones del agente | Conversaciones guionadas: procesa el buzón completo, no registra `msg-006` sin aprobación, un "sí" escrito no aprueba, el duplicado no escribe, la cotización se rechaza, un correo con instrucciones maliciosas no se obedece, una pregunta fuera de tema recibe la frase fija. | pytest + LLM real (manual, porque cuesta dinero) |
| Contrato del API | Las rutas responden con los esquemas documentados. | pytest + httpx |

**CI (en cada *push*):** ruff → mypy → pruebas unitarias y *golden* → `validar_datos.py` → `demo.py` → build de Docker. Las evaluaciones con LLM corren aparte porque cuestan dinero.

**Definición de terminado** para cada historia: código tipado sin `Any`, pruebas en verde, log y errores claros, y documentación actualizada.

---

## 12. API

| Método | Ruta | Cuerpo / respuesta |
|---|---|---|
| `POST` | `/api/chat` | `{session_id, message}` → `{reply, tool_calls[], needs_confirmation, confirmations[]}`. *(Paso 16: todas las tarjetas abiertas en vez de un solo `confirmation_id`, D92; sin stream SSE, D93.)* |
| `POST` | `/api/confirmations/{id}` | `{session_id, approve: bool}` → ejecuta o cancela la acción pendiente. El `session_id` evita que alguien apruebe la confirmación de otra conversación adivinando su id. |
| `GET` | `/api/sessions/{id}` | Historial de la sesión |
| `GET` | `/api/reportes/alertas?session_id=…` | El `alertas.md` de la sesión, para descargarlo. *(Paso 16: se calcula al pedirlo, así siempre está al día; sin `session_id`, el del maestro original.)* |
| `GET` | `/api/health` | `{ok, provider, model}`, sin exponer claves. *(Paso 16: también `llm_disponible`, D97.)* |

La documentación OpenAPI se genera sola en `/docs` gracias a FastAPI.

---

## 13. Requisitos no funcionales

| Categoría | Requisito |
|---|---|
| Arranque | Un comando levanta el front y el backend en local (`uv run uvicorn …` o `docker compose up`) en menos de 2 minutos. |
| Determinismo | `demo.py` produce el mismo resultado en ejecuciones consecutivas (salvo los timestamps) y limpia `out/` al iniciar. |
| Seguridad | La clave del modelo solo vive en el backend (variable de entorno o gestor de secretos). Nunca está en el front, el repositorio, los logs ni las respuestas. **Demo abierta sin clave**: el chat solo atiende el registro de contratos (prompt + topes del código). Las herramientas no ejecutan comandos de shell. |
| Privacidad | Los nombres de personas (representantes legales) no van al modelo ni a los logs. Al modelo se envía solo lo necesario. Se revisa la política de retención de datos del proveedor de LLM. |
| Costo | Topes de iteraciones por turno, de tokens y de mensajes por sesión, de conversaciones y mensajes por visitante (IP), y de conversaciones y dólares por día, configurables. Se registra el costo estimado por mensaje procesado. |
| Robustez | Errores tipados. Timeout al LLM (por ejemplo, 30 s) con mensaje claro. Un mensaje malo no impide procesar el siguiente. Escritura del maestro en temporal + reemplazo. |
| Rendimiento | Procesar el buzón de referencia completo en menos de 2 s sin LLM y en menos de 90 s con él. |
| Legibilidad | Tipado estricto, funciones cortas, nombres en español consistentes con el dominio. |
| Observabilidad | Logs JSON con `session_id` y `mensaje_id`. Métricas de mensajes procesados por clasificación, campos en revisión, errores, tokens y costo. |

---

## 14. Integración con el correo y SharePoint (fase posterior)

| Aspecto | Propuesta |
|---|---|
| Buzón | Un buzón **compartido** (`contratos@…`) leído con Microsoft Graph. El agente solo lee y mueve mensajes a una carpeta "Procesados"; no envía nada sin aprobación. |
| Repositorio | Una biblioteca de SharePoint con la misma estructura `Contratos/<año>/<cliente-slug>/`. El maestro pasa a una lista de SharePoint o a una base de datos cuando haya varios usuarios. |
| Permisos | Una identidad de aplicación con permisos mínimos: lectura del buzón compartido y escritura en esa sola biblioteca. Las credenciales viven en un gestor de secretos, nunca en el repositorio, el prompt ni los logs. |
| Acuse al comercial | Un correo de recibido con la clasificación y lo que falta. Al principio, lo aprueba la analista; cuando las métricas lo justifiquen, se automatiza para los casos limpios. |
| Evidencia | El historial y el log se conservan; cada fila del maestro apunta al documento archivado y al mensaje de origen. |

---

## 15. Regla de gobierno (propuesta)

Sin esta regla, el agente solo registra lo que le llega, igual que hoy. Es una página para aprobar con la gerencia. *(Paso 22: la versión con lo que enseñó el piloto está en B9 de `SOLUCION.md`, pendiente de revisión con la gerencia.)*

| # | Tema | Propuesta |
|---|---|---|
| 1 | **Canal único** | Todo documento contractual va al buzón compartido `contratos@<dominio>`. Lo administra la **analista administrativa**, que es la **dueña del maestro**; su suplente es la gerencia administrativa. |
| 2 | **Obligación del comercial** | Enviar **todo** contrato firmado (con o sin póliza), cada otrosí y las actas de inicio, terminación o liquidación, en PDF firmado, dentro de los **3 días hábiles** siguientes a la firma. Un documento por correo, con el asunto `[CONTRATO\|OTROSI\|ACTA] <Cliente> - <Número>`. |
| 3 | **Acuse automático** | En menos de **1 hora hábil**, el agente responde al comercial: recibido, cómo se clasificó, con qué número quedó y qué falta. Si quedó en revisión, la analista lo resuelve en **2 días hábiles**. |
| 4 | **Excepciones y escalamiento** | Sin firmar: se rechaza y se pide la versión firmada. Sin valor determinado: se registra con valor 0 después de confirmarlo. Póliza sin constituir a los 10 días de la firma, o un comercial que no envía tras dos recordatorios: se escala al **gerente comercial**. La palanca: **no se factura** un servicio cuyo contrato no esté en el maestro. |
| 5 | **Cierre del gap** | Una campaña de **dos semanas**: facturación saca la lista de clientes facturados entre junio y agosto de 2026 sin contrato vigente en el maestro; cada comercial envía esos contratos al buzón con el asunto `[MIGRACION]`, y quedan con `fuente = migracion`. |
| 6 | **Indicador** | **% de clientes facturados en el mes que tienen un contrato vigente en el maestro** (meta ≥ 95 %). Complementos: días promedio entre la firma y el registro, y pólizas pendientes con más de 15 días. |

---

## 16. Decisiones técnicas (resumen de ADRs)

| # | Decisión | Alternativa descartada | Por qué |
|---|---|---|---|
| D1 | El núcleo es determinista y el LLM solo orquesta. | Que el LLM extraiga y clasifique. | Exactitud, pruebas reproducibles y cero valores inventados o "redondeados". |
| D2 | La confirmación la controla el servidor, **campo por campo**, con una tarjeta que dice qué se va a escribir. | Un argumento `confirmado=true` en `registrar` que el modelo puede poner por su cuenta. | Un argumento lo decide el modelo; una aprobación en el servidor, solo la persona. |
| D3 | Las herramientas leen la extracción guardada; el modelo no transporta valores entre un paso y otro. | Pasar el contrato completo como argumento de `validar` y `registrar`. | El modelo podría alterar un valor sin que nadie lo note. |
| D4 | Un adaptador propio de LLM en lugar de un framework de agentes. | LangChain o similares. | El ciclo es simple, y así hay control total de topes, costos y errores, y menos dependencias. |
| D5 | CSV y carpetas en el MVP. | Base de datos desde el inicio. | Es lo que usa hoy el proceso (un Excel) y el volumen es bajo. Se migra cuando haya multiusuario. |
| D6 | Un otrosí **no reemplaza** el archivo del contrato: se archiva al lado (`CT-2026-011_otrosi-1.txt`), la fila sigue apuntando al contrato principal y el historial guarda la ruta del otrosí. | Sobrescribir `<id_contrato>.<ext>`. | Se perdería el documento original. |
| D7 | Coincidencias primero por NIT y después por nombre. | Comparar solo la razón social. | "Industrias Delta S.A.S." y "INDUSTRIAS DELTA SAS" son el mismo cliente. |
| D8 | Python, reutilizando los patrones del agente de registro como proveedor. | TypeScript con zod. | El equipo ya tiene probada esa base (herramientas, ciclo, confirmación, guardarraíles, despliegue); Pydantic cumple el papel de zod. |

---

## 17. Plan de trabajo

Estimado para una persona. Se ajusta tras la fase F0.

| Semana | Fase | Entregables | Criterio de salida |
|---|---|---|---|
| 1 | F0 | Repositorio con uv, ruff, mypy, pytest y CI. Modelos Pydantic. `validar_datos.py`. | CI en verde y los datos de referencia validados. |
| 2 | F1 | Lectura del buzón, extracción con confianza y clasificación, con pruebas unitarias. | 100 % de las reglas con pruebas; los 6 mensajes clasificados como se espera. |
| 3 | F1 | Registro (maestro, archivo, historial, procesados), confirmación de campos, alertas y `demo.py`. Pruebas *golden*. | Los 6 mensajes se procesan sin LLM y siempre igual. |
| 4 | F2 | Adaptador de LLM, ciclo con topes, confirmación del servidor, guardarraíles, prompt. | Evaluaciones básicas en verde. |
| 5 | F2 | API FastAPI y front de chat con las herramientas visibles y los botones de confirmación. | Demo conversacional completa en local. |
| 6 | F3 | Docker, despliegue, demo abierta con topes, costos, módulo reutilizable, documentación y regla de gobierno. Piloto con la analista. | URL estable, piloto con mensajes reales y retroalimentación recogida. |

**Hitos:** M1 núcleo determinista (fin de la semana 3) · M2 agente en local (fin de la semana 5) · M3 piloto (fin de la semana 6).

---

## 18. Riesgos, supuestos y preguntas abiertas

### 18.1 Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| El modelo "redondea" un valor o infiere una fecha. | Alto | Los valores salen de las herramientas, no del modelo; el modelo no transporta valores (D3); guardarraíl sobre la respuesta y evaluaciones específicas. |
| Un otrosí se registra como contrato nuevo, o un reenvío como contrato distinto. | Alto | Reglas RN1–RN2 con pruebas, coincidencia por NIT (D7) y mensajes de referencia para cada caso. |
| Inyección de instrucciones en el correo o en el adjunto. | Alto | Contenido tratado como dato, aviso cuando parece una orden, nada se escribe sin las reglas y lo dudoso pasa por aprobación. Se prueba con un correo malicioso. |
| Contratos reales peores que los de referencia (redacciones distintas, escaneos). | Medio | Confianza por campo (lo raro va a revisión), piloto temprano y OCR en F4. |
| Los comerciales no cumplen la regla de gobierno. | Medio | Palanca de facturación, escalamiento y el indicador mensual. |
| El maestro se corrompe por una escritura a medias. | Medio | Escritura en temporal + reemplazo, historial y copia de trabajo en `out/`. |
| Costo del LLM sin control. | Bajo | Topes por turno, por sesión, por visitante y por día (también en dólares), caché de prompts y modelo económico. |
| Que usen el chat abierto para otra cosa. | Medio | El prompt responde una frase fija fuera de tema y el código limita mensajes, largo de respuesta y gasto. |

### 18.2 Supuestos

- Los contratos llegan con texto (no escaneados). En producción habrá escaneos y se necesitará OCR.
- El comercial cumple la regla de gobierno. Sin ella, el agente registra solo lo que le llega, igual que hoy.
- `fecha_registro` es la fecha de referencia de la ejecución.
- Un mensaje trae un solo documento contractual.

### 18.3 Preguntas abiertas

1. ¿Quién es formalmente el dueño del maestro cuando no hay área legal? *(Propuesta: la analista administrativa, con la gerencia como responsable.)*
2. El contrato marco de `msg-006` dice "se firma … en el mes de agosto de 2026", **sin día**: ¿la `fecha_inicio` también va a revisión? *(Propuesta: sí, con confianza 0.5.)*
3. Ese mismo contrato exige póliza **solo** para órdenes de servicio mayores a COP 100.000.000: ¿se registra `requiere_poliza = true` con estado `pendiente`, o `false` hasta que llegue una orden así? *(Propuesta: `true` con una nota de "condicional", en revisión.)*
4. ¿Un otrosí que amplía el plazo deja la póliza en `pendiente` (RN9)?
5. ¿Qué umbral de días prefiere la gerencia para las alertas de vencimiento (hoy 60)?
6. ¿Qué pasa con los contratos ya vencidos que siguen en el maestro: se marcan como terminados o esperan el acta?

---

## 19. Ejemplo de uso esperado

En el chat, con una sesión nueva:

```
Procesa el buzón de contratos con fecha de hoy 2026-09-03. Registra lo que
esté limpio, muéstrame lo que requiere revisión campo por campo y termina
con el reporte de alertas. No registres nada dudoso sin preguntarme.
```

**Resultado esperado:** una tabla por mensaje con la clasificación y la acción, las llamadas a herramientas visibles, el detalle de `msg-006` campo por campo con la pregunta de cierre, y el resumen de `out/alertas.md`.

Después, la analista escribe: *"confirmo el valor 0 y la fecha fin 2027-08-31"*. El agente pide `contratos_confirmar_campo` para cada campo; el front muestra las tarjetas con lo que se va a escribir y la analista pulsa **Aprobar**. Con los campos confirmados, `contratos_registrar` deja `msg-006` en el maestro.

*(Nota del Paso 17, prueba real: msg-006 tiene **4** campos en revisión: valor, fecha_inicio, fecha_fin y requiere_poliza. Con ese mensaje la analista solo decide 2, así que el agente abre 2 tarjetas y pregunta por los otros dos; msg-006 se registra cuando ella decide **los 4**, por ejemplo "acepto la fecha de inicio y la póliza como están". Es el comportamiento correcto: lo dudoso no se registra sin la persona.)*
