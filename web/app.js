// La página del chat (Paso 17): habla con la API y pinta lo que pasa.
//
// Qué hace:
//   - envía cada mensaje a POST /api/chat y pinta el turno: la tabla de herramientas (en
//     orden, con su estado), la respuesta del agente y los avisos de los guardarraíles;
//   - muestra las tarjetas abiertas con los botones Aprobar y Rechazar, que llaman a
//     POST /api/confirmations/{id}. Escribir "sí" no aprueba: lo decide el servidor;
//   - mientras el agente trabaja, muestra "pensando" y bloquea los botones (un turno a la
//     vez, D94);
//   - guarda el id de la conversación por pestaña (sessionStorage, D103): si se recarga la
//     página, la vuelve a pintar con GET /api/sessions/{id}.
//
// Seguridad: todo el texto se pone con textContent o con markdown.js, NUNCA con innerHTML.
// Así un correo con "<script>" se ve como texto y no se ejecuta.

import { textoConversacionPerdida } from "./avisos.js";
import { analizar, construir } from "./markdown.js";

const CLAVE_SESION = "registro-contratos.sesion";
// El id de arranque del servidor cuando empezó la conversación (D140).
const CLAVE_INSTANCIA = "registro-contratos.instancia";
const MAXIMO_CARACTERES = 4000;
const RUTA_ALERTAS = "/api/reportes/alertas";

// Los mismos símbolos del chat de la terminal (scripts/chat.py).
const MARCAS = {
  ok: ["✓", "bien"],
  error: ["✗", "falló"],
  pendiente: ["⏸", "espera aprobación"],
  rechazada: ["⊘", "rechazada"],
  cancelada: ["⊗", "cancelada"],
  no_ejecutada: ["○", "no se ejecutó"],
};
// Cómo terminó un turno, cuando no fue una respuesta normal: se pinta como aviso.
const MOTIVOS_DE_AVISO = new Set([
  "tope_iteraciones",
  "tope_tokens_sesion",
  "error_modelo",
  "rechazo",
  "respuesta_cortada",
  "contexto_lleno",
]);

/** Atajo para buscar un elemento de index.html por su id. */
const $ = (id) => document.getElementById(id);

// Lo que la página recuerda mientras está abierta.
const estado = {
  sesionId: sessionStorage.getItem(CLAVE_SESION),
  // D140: con qué arranque del servidor empezó la conversación, y cuál es el de ahora.
  instanciaDeLaSesion: sessionStorage.getItem(CLAVE_INSTANCIA),
  instanciaServidor: null,
  minutosSesion: 0,
  ocupado: false,
  chatDisponible: false,
  tarjetas: [],
  tokens: 0,
  costo: null, // null = no se conoce la tarifa del modelo (por ejemplo, el de demostración)
  temporizador: null,
};

// --- Hablar con la API ----------------------------------------------------------------

class ErrorDeApi extends Error {
  constructor(mensaje, codigo) {
    super(mensaje);
    this.codigo = codigo;
  }
}

/**
 * Un pedido a la API. Devuelve el JSON de la respuesta o lanza ErrorDeApi con el mensaje en
 * español que manda el servidor ({"error": "…"}).
 */
async function pedir(metodo, ruta, cuerpo) {
  let respuesta;
  try {
    respuesta = await fetch(ruta, {
      method: metodo,
      headers: cuerpo ? { "Content-Type": "application/json" } : {},
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
  } catch {
    throw new ErrorDeApi("No se pudo conectar con el servidor. Revise que esté encendido.", 0);
  }
  const datos = await respuesta.json().catch(() => null);
  if (!respuesta.ok) {
    let mensaje = datos?.error ?? `El servidor respondió con el código ${respuesta.status}.`;
    if (Array.isArray(datos?.details)) mensaje += ` ${datos.details.join("; ")}`;
    throw new ErrorDeApi(mensaje, respuesta.status);
  }
  return datos;
}

// --- Piezas para pintar -----------------------------------------------------------------

/** Crea un elemento con su clase y su texto (siempre como texto, nunca como HTML). */
function elemento(etiqueta, clase, texto) {
  const nuevo = document.createElement(etiqueta);
  if (clase) nuevo.className = clase;
  if (texto !== undefined) nuevo.textContent = texto;
  return nuevo;
}

function agregarALaConversacion(nodo) {
  $("bienvenida").hidden = true;
  $("conversacion").appendChild(nodo);
  nodo.scrollIntoView({ block: "end", behavior: "smooth" });
}

/** Lo que hizo la analista: un mensaje, o un botón (Aprobar / Rechazar). */
function pintarAnalista(entrada) {
  if (entrada.action === "approve" || entrada.action === "reject") {
    const clase = entrada.action === "approve" ? "accion aprobada" : "accion rechazada";
    const marca = entrada.action === "approve" ? "✓ " : "⊘ ";
    agregarALaConversacion(elemento("p", clase, marca + entrada.text));
    return;
  }
  const burbuja = elemento("article", "burbuja analista");
  burbuja.appendChild(elemento("h2", "quien", "Usted"));
  burbuja.appendChild(elemento("p", "texto-analista", entrada.text));
  agregarALaConversacion(burbuja);
}

/** La tabla de herramientas de un turno, en el orden en que se llamaron. */
function tablaDeHerramientas(llamadas) {
  const detalles = elemento("details", "herramientas");
  detalles.open = true;
  detalles.appendChild(
    elemento("summary", "", `Herramientas de este turno (${llamadas.length})`),
  );
  const contenedor = elemento("div", "tabla-contenedor");
  const tabla = elemento("table");
  const filaCabeza = elemento("tr");
  for (const titulo of ["#", "Estado", "Herramienta", "Argumentos", "Resultado"]) {
    filaCabeza.appendChild(elemento("th", "", titulo));
  }
  tabla.appendChild(elemento("thead")).appendChild(filaCabeza);
  const cuerpo = tabla.appendChild(elemento("tbody"));
  llamadas.forEach((llamada, posicion) => {
    const [marca, nombre] = MARCAS[llamada.status] ?? ["?", llamada.status];
    const fila = elemento("tr", `estado-${llamada.status}`);
    fila.appendChild(elemento("td", "numero", String(posicion + 1)));
    const celdaEstado = elemento("td", "marca", marca);
    celdaEstado.title = nombre;
    fila.appendChild(celdaEstado);
    fila.appendChild(elemento("td")).appendChild(elemento("code", "", llamada.tool));
    fila.appendChild(elemento("td")).appendChild(
      elemento("code", "argumentos", JSON.stringify(llamada.arguments)),
    );
    const resultado = fila.appendChild(elemento("td", "", llamada.summary));
    if (llamada.suspicious) {
      resultado.appendChild(
        elemento("span", "sospechoso", " ⚠ trae texto de un correo o documento que parece una orden"),
      );
    }
    cuerpo.appendChild(fila);
  });
  contenedor.appendChild(tabla);
  detalles.appendChild(contenedor);
  return detalles;
}

/** Texto corto de tokens y costo: "1.234 tokens · ≈ US$0,00012". */
function textoUso(tokens, costo) {
  const numero = tokens.toLocaleString("es-CO");
  if (costo === null || costo === undefined) return `${numero} tokens`;
  return `${numero} tokens · ≈ US$${costo.toLocaleString("es-CO", { maximumFractionDigits: 5 })}`;
}

/** Un turno del agente: herramientas, respuesta, avisos y lo que costó. */
function pintarAgente(turno) {
  const clase = MOTIVOS_DE_AVISO.has(turno.reason) ? "burbuja agente con-aviso" : "burbuja agente";
  const burbuja = elemento("article", clase);
  burbuja.appendChild(elemento("h2", "quien", "Agente"));
  if (turno.tool_calls?.length) burbuja.appendChild(tablaDeHerramientas(turno.tool_calls));
  const contenido = elemento("div", "markdown");
  contenido.appendChild(construir(analizar(turno.text ?? turno.reply ?? ""), document));
  burbuja.appendChild(contenido);
  for (const aviso of turno.warnings ?? []) burbuja.appendChild(elemento("p", "aviso", aviso));
  // Un botón que no llamó al modelo gasta 0 tokens: no se muestra, para no hacer ruido.
  if (turno.usage?.total) {
    burbuja.appendChild(
      elemento("p", "discreto", `Este turno: ${textoUso(turno.usage.total, turno.usage.cost_usd)}`),
    );
  }
  agregarALaConversacion(burbuja);
}

/** Las tarjetas abiertas, con los botones Aprobar y Rechazar. */
function pintarTarjetas(tarjetas) {
  estado.tarjetas = tarjetas ?? [];
  const lista = $("lista-tarjetas");
  lista.replaceChildren();
  for (const tarjeta of estado.tarjetas) {
    const item = elemento("li", "tarjeta");
    item.appendChild(elemento("p", "tarjeta-id", `${tarjeta.id} · ${tarjeta.tool}`));
    item.appendChild(elemento("p", "tarjeta-texto", tarjeta.card));
    const botones = elemento("div", "tarjeta-botones");
    const aprobar = elemento("button", "boton aprobar", "Aprobar");
    aprobar.type = "button";
    aprobar.addEventListener("click", () => resolverTarjeta(tarjeta, true));
    const rechazar = elemento("button", "boton rechazar", "Rechazar");
    rechazar.type = "button";
    rechazar.addEventListener("click", () => resolverTarjeta(tarjeta, false));
    botones.append(aprobar, rechazar);
    item.appendChild(botones);
    lista.appendChild(item);
  }
  $("tarjetas").hidden = estado.tarjetas.length === 0;
  actualizarControles();
}

function pintarCosto() {
  $("costo").textContent = estado.tokens ? `Conversación: ${textoUso(estado.tokens, estado.costo)}` : "";
}

function sumarUso(uso) {
  if (!uso) return;
  estado.tokens += uso.total;
  if (uso.cost_usd !== null && uso.cost_usd !== undefined) {
    estado.costo = (estado.costo ?? 0) + uso.cost_usd;
  }
  pintarCosto();
}

function mostrarError(mensaje) {
  const caja = $("error");
  caja.textContent = mensaje;
  caja.hidden = !mensaje;
}

// --- Estado de la pantalla ------------------------------------------------------------

/** Activa o desactiva la caja de texto y los botones según lo que está pasando. */
function actualizarControles() {
  const bloqueado = estado.ocupado || !estado.chatDisponible;
  $("mensaje").disabled = bloqueado;
  $("enviar").disabled = bloqueado;
  $("nueva-conversacion").disabled = estado.ocupado;
  for (const boton of $("lista-tarjetas").querySelectorAll("button")) boton.disabled = bloqueado;
}

/** Muestra "El agente está trabajando… N s" mientras dura un turno. */
function ponerOcupado(ocupado) {
  estado.ocupado = ocupado;
  $("pensando").hidden = !ocupado;
  clearInterval(estado.temporizador);
  if (ocupado) {
    const inicio = Date.now();
    $("segundos").textContent = "0";
    estado.temporizador = setInterval(() => {
      $("segundos").textContent = String(Math.round((Date.now() - inicio) / 1000));
    }, 1000);
  }
  actualizarControles();
}

function guardarSesion(sesionId) {
  // Una conversación nueva queda unida al arranque del servidor que la creó (D140).
  if (sesionId !== estado.sesionId || !estado.instanciaDeLaSesion) {
    estado.instanciaDeLaSesion = estado.instanciaServidor;
    if (estado.instanciaServidor) sessionStorage.setItem(CLAVE_INSTANCIA, estado.instanciaServidor);
  }
  estado.sesionId = sesionId;
  sessionStorage.setItem(CLAVE_SESION, sesionId);
  // El reporte de alertas de ESTA conversación (con lo que registró).
  $("descargar-alertas").href = `${RUTA_ALERTAS}?session_id=${encodeURIComponent(sesionId)}`;
}

function olvidarSesion() {
  estado.sesionId = null;
  estado.instanciaDeLaSesion = null;
  sessionStorage.removeItem(CLAVE_SESION);
  sessionStorage.removeItem(CLAVE_INSTANCIA);
  $("descargar-alertas").href = RUTA_ALERTAS;
}

/** ¿Hay algo de una conversación pintado en pantalla (además de la bienvenida)? */
function hayConversacionEnPantalla() {
  return [...$("conversacion").children].some((hijo) => hijo.id !== "bienvenida");
}

/**
 * El servidor dijo que la conversación no existe (D140). Se pregunta al servidor su id de
 * arranque para explicar la causa real (se reinició, o venció) y se deja una línea
 * divisoria: lo de arriba ya no lo recuerda el agente, lo de abajo es una conversación nueva.
 */
async function conversacionPerdida({ mensajePerdido = false } = {}) {
  const instanciaDeLaSesion = estado.instanciaDeLaSesion;
  await revisarServidor();
  const texto = textoConversacionPerdida({
    instanciaDeLaSesion,
    instanciaActual: estado.instanciaServidor,
    minutos: estado.minutosSesion,
    mensajePerdido,
  });
  olvidarSesion();
  pintarTarjetas([]);
  estado.tokens = 0;
  estado.costo = null;
  pintarCosto();
  if (hayConversacionEnPantalla()) {
    mostrarError("");
    agregarALaConversacion(elemento("p", "separador", texto));
  } else {
    mostrarError(texto);
  }
}

/** Deja la pantalla como recién abierta. */
function limpiarConversacion() {
  for (const hijo of [...$("conversacion").children]) {
    if (hijo.id !== "bienvenida") hijo.remove();
  }
  $("bienvenida").hidden = false;
  pintarTarjetas([]);
  estado.tokens = 0;
  estado.costo = null;
  pintarCosto();
  // El aviso de error NO se borra aquí: restaurar() también limpia, y un error recién
  // mostrado (por ejemplo, "esa confirmación ya no está pendiente") debe seguir visible.
}

// --- Acciones de la analista ----------------------------------------------------------

/**
 * Hace un turno con el servidor: bloquea la pantalla, espera y pinta el resultado.
 * `alResponder` pinta algo antes del turno (por ejemplo, "Aprobó conf-1…").
 */
async function hacerTurno(pedido, alResponder) {
  ponerOcupado(true);
  mostrarError("");
  try {
    const turno = await pedido();
    guardarSesion(turno.session_id);
    alResponder?.();
    pintarAgente(turno);
    pintarTarjetas(turno.confirmations);
    sumarUso(turno.usage);
    return true;
  } catch (error) {
    mostrarError(error.message);
    return error;
  } finally {
    ponerOcupado(false);
  }
}

async function enviarMensaje(texto) {
  if (estado.ocupado || !estado.chatDisponible) return;
  pintarAnalista({ action: "message", text: texto });
  $("mensaje").value = "";
  actualizarContador();
  const cuerpo = { message: texto };
  if (estado.sesionId) cuerpo.session_id = estado.sesionId;
  const resultado = await hacerTurno(() => pedir("POST", "/api/chat", cuerpo));
  if (resultado instanceof ErrorDeApi && resultado.codigo === 404) {
    // La conversación ya no existe (reinicio o vencimiento): se avisa con la causa real y el
    // próximo mensaje abre una nueva. Este mensaje no se atendió (D140).
    await conversacionPerdida({ mensajePerdido: true });
  }
  $("mensaje").focus();
}

async function resolverTarjeta(tarjeta, aprobar) {
  if (estado.ocupado || !estado.sesionId) return;
  const sesionId = estado.sesionId;
  const resultado = await hacerTurno(
    () =>
      pedir("POST", `/api/confirmations/${encodeURIComponent(tarjeta.id)}`, {
        session_id: sesionId,
        approve: aprobar,
      }),
    () =>
      pintarAnalista({
        action: aprobar ? "approve" : "reject",
        text: `${aprobar ? "Aprobó" : "Rechazó"} ${tarjeta.id}: ${tarjeta.card}`,
      }),
  );
  if (resultado instanceof ErrorDeApi && resultado.codigo === 404) {
    // La tarjeta ya no estaba pendiente (o la conversación venció): se vuelve a leer.
    await restaurar({ silencioso: true });
  }
}

function nuevaConversacion() {
  if (estado.ocupado) return;
  if (
    estado.tarjetas.length > 0 &&
    !window.confirm("Hay confirmaciones pendientes que no se ejecutarán. ¿Empezar otra conversación?")
  ) {
    return;
  }
  olvidarSesion();
  limpiarConversacion();
  mostrarError("");
  $("mensaje").focus();
}

// --- Arranque --------------------------------------------------------------------------

/** Vuelve a pintar la conversación guardada en esta pestaña (D103). */
async function restaurar({ silencioso = false } = {}) {
  if (!estado.sesionId) return;
  try {
    const sesion = await pedir("GET", `/api/sessions/${encodeURIComponent(estado.sesionId)}`);
    limpiarConversacion();
    guardarSesion(sesion.session_id);
    for (const entrada of sesion.transcript) {
      if (entrada.role === "analyst") pintarAnalista(entrada);
      else pintarAgente(entrada);
    }
    pintarTarjetas(sesion.confirmations);
    estado.tokens = sesion.usage.total;
    estado.costo = sesion.usage.cost_usd ?? null;
    pintarCosto();
  } catch (error) {
    if (error.codigo === 404) {
      // Al recargar la página o tras un botón: la conversación ya no existe (D140).
      await conversacionPerdida();
    } else if (!silencioso) {
      mostrarError(error.message);
    }
  }
}

async function revisarServidor() {
  try {
    const salud = await pedir("GET", "/api/health");
    estado.chatDisponible = salud.llm_disponible;
    estado.instanciaServidor = salud.instance_id || null;
    estado.minutosSesion = salud.session_minutes ?? 0;
    $("estado-servidor").textContent = salud.llm_disponible
      ? `Modelo: ${salud.model}`
      : "Sin modelo: el chat no está disponible";
    $("franja-demo").hidden = !salud.demo;
    $("franja-sin-clave").hidden = salud.llm_disponible;
  } catch (error) {
    estado.chatDisponible = false;
    estado.instanciaServidor = null;
    $("estado-servidor").textContent = "Sin conexión con el servidor";
    mostrarError(error.message);
  }
  actualizarControles();
}

function actualizarContador() {
  $("contador").textContent = `${$("mensaje").value.length} / ${MAXIMO_CARACTERES}`;
}

function conectarEventos() {
  $("formulario").addEventListener("submit", (evento) => {
    evento.preventDefault();
    const texto = $("mensaje").value.trim();
    if (texto) enviarMensaje(texto);
  });
  // Enter envía; Mayús + Enter hace una nueva línea.
  $("mensaje").addEventListener("keydown", (evento) => {
    if (evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
      evento.preventDefault();
      $("formulario").requestSubmit();
    }
  });
  $("mensaje").addEventListener("input", actualizarContador);
  $("nueva-conversacion").addEventListener("click", nuevaConversacion);
}

async function iniciar() {
  conectarEventos();
  if (estado.sesionId) guardarSesion(estado.sesionId);
  await revisarServidor();
  await restaurar();
  if (estado.chatDisponible) $("mensaje").focus();
}

iniciar();
