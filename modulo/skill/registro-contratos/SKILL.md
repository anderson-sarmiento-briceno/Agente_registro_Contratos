---
name: "registro-contratos"
description: "Conocimiento del proceso de registro de contratos vigentes: qué es el maestro, cómo se clasifica cada mensaje (nuevo, actualización, duplicado, rechazado), qué campos van a revisión, las pólizas y las alertas. Úsala al trabajar con el buzón de contratos o el maestro."
---

<!-- Archivo generado por scripts/exportar_modulo.py desde knowledge/registro-contratos.md (versión 3) y config/reglas.yaml (versión 2). No lo edite a mano: cambie la fuente y vuelva a exportar. -->

# Conocimiento del proceso de registro de contratos

Los números del negocio (umbrales, días de alerta, fecha de corte, países, monedas y tipos de póliza) no están escritos aquí: están en la sección **Valores configurados**, al final, que se arma desde la configuración vigente.

## El proceso

- Los comerciales negocian los contratos con los clientes y envían el documento firmado al buzón de contratos.
- La analista revisa cada mensaje y registra el contrato en el **maestro de contratos vigentes**, que vive en SharePoint, y archiva el documento en la biblioteca de contratos.
- El maestro dejó de actualizarse en la **fecha de corte**. Por eso hay contratos firmados después de esa fecha que todavía no están registrados: el trabajo es ponerlo al día y mantenerlo así.

## El maestro de contratos

Es una tabla con una fila por contrato. Sus columnas:

| Columna | Qué guarda |
|---|---|
| `id_contrato` | El número del contrato tal como aparece en el documento (por ejemplo, `CT-2026-011`). Si el documento no trae número, se genera uno con la forma `AUTO-<año>-<secuencia>`. |
| `cliente` | La razón social del cliente: la parte del contrato que no es la empresa. |
| `nit_cliente` | El identificador tributario del cliente, sin puntos ni dígito de verificación. |
| `pais` | El país del cliente, en código de dos letras. Se deduce del identificador y del domicilio. |
| `objeto` | De qué trata el contrato, recortado si es muy largo. |
| `valor` y `moneda` | El valor total y su moneda. Un contrato **por demanda** no tiene valor fijo: queda con valor 0. |
| `fecha_inicio` y `fecha_fin` | La vigencia del contrato. |
| `requiere_poliza` y `tipo_poliza` | Si el contrato exige pólizas y cuáles. |
| `estado_poliza` | `vigente`, `pendiente`, `vencida` o `no_aplica`. |
| `comercial` | El comercial responsable (quien envió el contrato). |
| `ruta_sharepoint` | Dónde quedó archivado el documento. |
| `fecha_registro` | El día en que el contrato entró al maestro. |
| `fuente` | De dónde vino la fila: `buzon`, `manual` o `migracion`. |

El maestro original nunca se modifica: el agente trabaja sobre una **copia de trabajo**, y todo lo que registra queda en esa copia.

## Tipos de documento

El tipo se decide por el **contenido** del adjunto, nunca por el nombre del archivo.

- **Contrato**: tiene un encabezado de contrato, las dos partes con su identificador y una cláusula de objeto.
- **Otrosí**: modifica un contrato existente. Trae el número del contrato que modifica y solo los datos que cambian (por ejemplo, el valor o la fecha de fin).
- **Contrato marco**: fija condiciones para órdenes de servicio futuras. Puede no tener un valor determinado (por demanda) o exigir pólizas solo para ciertas órdenes.
- **Acta de inicio**: dice desde qué día corre un contrato que ya está en el maestro. Si la fecha coincide con la del maestro, no cambia nada y el acta se archiva con el contrato. Si es distinta, la fecha de inicio va a revisión y la analista decide cuál es la real. La fecha de fin no se recalcula sola.
- **Póliza de seguro**: no es un contrato. Si llega en el mismo correo que el contrato y lo cubre (el mismo contrato, cada tipo exigido y vigente hasta el fin del contrato), al registrar se avisa, y la analista puede marcarla **vigente** con su aprobación.
- **Borrador** (dice «BORRADOR» o la firma está en blanco): no está firmado. Se rechaza y se pide la versión firmada.
- **Otros documentos** (una cotización, una propuesta, una pregunta, un acta de terminación o de liquidación): no se registran.

## Clasificaciones

Cada mensaje queda en una de cuatro clasificaciones:

- **nuevo**: el contrato no coincide con ninguno del maestro. Se agrega una fila. Si el cliente ya tiene otros contratos y ninguno coincide, igual es nuevo, pero llega con un aviso para que la analista revise que no sea el mismo contrato escrito distinto.
- **actualizacion**: el documento corresponde a un contrato que ya está en el maestro y cambia algún dato (valor, moneda, fechas o póliza), o es un otrosí. Se modifica esa fila y el cambio queda en el historial.
- **duplicado**: el contrato ya está en el maestro con los mismos datos (el mismo número, valor y fechas). No se escribe nada; el mensaje solo se marca como procesado.
- **rechazado**: el mensaje no trae un contrato (sin adjunto, o un documento sin partes ni objeto), o es un otrosí o un acta de un contrato que no está en el maestro. No se escribe nada y se informa el motivo. Un mensaje que la analista **descarta** (por ejemplo, un reenvío con un valor equivocado) también queda así, con su motivo.
- Un otrosí que no dice el número del contrato se asocia al único contrato del cliente; si el cliente tiene varios, se rechaza y se pide el número al comercial.
- Un contrato que llega otra vez con **otro valor** y sin otrosí deja el valor en revisión: un cambio de valor de verdad llega con un otrosí.

Para saber si un contrato ya está en el maestro se busca, en este orden: por el **mismo número** de contrato; por el **mismo identificador del cliente con el mismo valor y las mismas fechas**; y por el **mismo identificador del cliente con un objeto muy parecido**.

## Confianza y revisión

- Cada dato extraído tiene una **confianza** entre 0 y 1 y el **método** con que se encontró. Por ejemplo, una fecha escrita en el contrato es más confiable que una calculada a partir de un plazo en meses.
- Un dato que no aparece en el documento queda vacío, con confianza 0. Nunca se completa con una suposición.
- Un campo va a **revisión** cuando su confianza es menor que el umbral de revisión, o cuando choca con el maestro (por ejemplo, el mismo número de contrato con otro identificador de cliente).
- Casos que suelen ir a revisión: un contrato por demanda (valor 0), una fecha de firma sin día ("en el mes de agosto de 2026"), fechas que dependen de esa firma, y una póliza que se exige solo en ciertos casos.
- Mientras un mensaje tenga campos en revisión, **no se registra**. La analista decide cada campo: lo **acepta** como está o lo **corrige** con el valor correcto. Su decisión queda guardada con quién la tomó y cuándo, y el campo pasa a confianza 1.
- Si un mensaje se vuelve a extraer, los campos que la analista ya confirmó se conservan.

## Pólizas

- Los tipos de póliza posibles están en Valores configurados (por ejemplo, de cumplimiento o de calidad).
- Un contrato nuevo que exige póliza queda con la póliza **pendiente** hasta que se reciba; uno que no la exige queda `no_aplica`.
- Si un otrosí **amplía el plazo** de un contrato que tiene póliza, la póliza vuelve a quedar **pendiente**: hay que ampliar también su vigencia.
- Si el correo dice algo distinto del contrato sobre la póliza, manda el contrato firmado y el campo va a revisión.

## Comerciales

- El remitente de cada mensaje se busca en la lista de comerciales registrados.
- Si no está, el contrato se procesa igual, la columna `comercial` queda vacía y aparece en el reporte de alertas para completarla.

## Archivo de los documentos

- Cada documento registrado se archiva en `Contratos/<año de inicio>/<cliente>/<número de contrato>.<extensión>`, dentro de la copia de trabajo de SharePoint.
- Un otrosí se archiva **al lado** del contrato que modifica (por ejemplo, `CT-2026-011_otrosi-1.txt`), sin reemplazar el original. Igual el acta de inicio (`CT-2026-006_acta-inicio.txt`) y la póliza que la analista marcó vigente (`CT-2026-021_poliza_msg-107.txt`).
- Cada mensaje procesado deja una línea en el historial, y procesarlo dos veces no duplica nada.

## Reporte de alertas

`contratos_alertas` genera el reporte de alertas (la analista lo descarga desde la página) con cinco secciones:

1. **Vencen pronto**: contratos que terminan dentro de los días de alerta configurados.
2. **Pólizas pendientes**: contratos que exigen póliza y no la tienen vigente.
3. **Registrados desde la fecha de corte**: lo que se puso al día en el periodo que se está cubriendo.
4. **Ya vencidos**: contratos cuya fecha de fin ya pasó y siguen en el maestro.
5. **Sin comercial asignado**: contratos cuyo remitente no está registrado.

Un mismo contrato puede salir en varias secciones.

## Glosario

- **NIT** (Colombia), **RUC** (Ecuador, Perú y Panamá) y **RTN** (Honduras): identificadores tributarios de las empresas.
- **Otrosí**: documento que modifica un contrato ya firmado.
- **Póliza de cumplimiento**: garantiza que el contratista cumpla el contrato. **De calidad**: que el servicio cumpla lo pactado. **De salarios y prestaciones**: el pago al personal. **De responsabilidad civil**: daños a terceros.
- **Contrato por demanda**: no tiene un valor total fijo; se paga según lo que se pida.

## Valores configurados (config/reglas.yaml, versión 2)

- Empresa propia: Periferia IT Group S.A.S. (identificador 900123456). En cada contrato, la otra parte es el cliente.
- Umbral de revisión: un campo con confianza menor a 0.8 va a revisión.
- Similitud del objeto para considerar que es el mismo contrato del mismo cliente: 0.9 o más.
- Alertas de vencimiento: contratos que terminan dentro de 60 días o menos.
- Fecha de corte (desde cuándo el maestro dejó de actualizarse): 2026-05-30.
- Países:
  - CO · Colombia: identificador NIT, moneda COP
  - EC · Ecuador: identificador RUC, moneda USD
  - PE · Perú: identificador RUC, moneda PEN
  - PA · Panamá: identificador RUC, moneda PAB
  - HN · Honduras: identificador RTN, moneda HNL
- Monedas aceptadas: COP, USD, PEN, PAB, HNL.
- Tipos de póliza: cumplimiento, calidad, salarios_prestaciones, responsabilidad_civil.
