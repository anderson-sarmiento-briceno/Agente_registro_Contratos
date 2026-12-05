// Markdown propio y seguro para las respuestas del agente (Paso 17, D101).
//
// El agente responde con Markdown: tablas, negritas, listas y títulos. Una librería común
// (como "marked") lo convierte en HTML y lo mete en la página con innerHTML. Eso es
// peligroso: si una respuesta trajera "<img src=x onerror=…>" copiado de un correo, el
// navegador lo ejecutaría. Aquí NUNCA se arma HTML como texto. Se hace en dos pasos:
//
//   1. analizar(texto): lee el Markdown y devuelve una lista de "bloques" (objetos
//      simples, sin nada del navegador). Se prueba con `node --test`.
//   2. construir(bloques, document): crea cada elemento con createElement y le pone el
//      texto con textContent / createTextNode. Un "<script>" escrito en la respuesta sale
//      como esas letras, tal cual, y no se ejecuta.
//
// Solo se reconoce lo que usa el agente: párrafos, títulos (#), negrita (**x**), cursiva
// (*x*), código (`x` y bloques ```), listas (-, *, 1.) con sangría, tablas (| a | b |) y la
// línea separadora (---). Cualquier otra cosa (enlaces, imágenes, HTML) se muestra como
// texto. Los enlaces no se vuelven clicables a propósito: un correo podría colar uno falso.

// --- 1. Analizar ------------------------------------------------------------------------

const PATRON_TITULO = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const PATRON_SEPARADOR = /^\s*([-*_])(\s*\1){2,}\s*$/;
const PATRON_ITEM = /^(\s*)([-*+•]|\d+[.)])\s+(.*)$/;
const PATRON_CERCA = /^\s*```/;
const PATRON_SEPARADOR_TABLA = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
// Negrita, código en línea o cursiva. La cursiva exige que no empiece ni termine con un
// espacio, para que "2 * 3 * 4" no se vuelva cursiva.
const PATRON_EN_LINEA = /(\*\*(?=\S)[\s\S]*?\S\*\*|`[^`]+`|\*(?=[^\s*])[^*]*?[^\s*]\*|\*[^\s*]\*)/g;

/**
 * Las partes de una línea: texto, negrita, cursiva o código.
 * Ejemplo: "Hay **4** campos" → [texto "Hay ", negrita "4", texto " campos"].
 * @param {string} texto
 * @returns {{tipo: string, texto: string}[]}
 */
export function analizarEnLinea(texto) {
  const partes = [];
  let desde = 0;
  for (const coincidencia of texto.matchAll(PATRON_EN_LINEA)) {
    const marca = coincidencia[0];
    const inicio = coincidencia.index ?? 0;
    if (inicio > desde) partes.push({ tipo: "texto", texto: texto.slice(desde, inicio) });
    if (marca.startsWith("**")) partes.push({ tipo: "negrita", texto: marca.slice(2, -2) });
    else if (marca.startsWith("`")) partes.push({ tipo: "codigo", texto: marca.slice(1, -1) });
    else partes.push({ tipo: "cursiva", texto: marca.slice(1, -1) });
    desde = inicio + marca.length;
  }
  if (desde < texto.length) partes.push({ tipo: "texto", texto: texto.slice(desde) });
  return partes;
}

/** Varias líneas de un mismo párrafo: se conservan los saltos de línea. */
function analizarLineas(lineas) {
  const partes = [];
  lineas.forEach((linea, posicion) => {
    if (posicion > 0) partes.push({ tipo: "salto", texto: "" });
    partes.push(...analizarEnLinea(linea.trim()));
  });
  return partes;
}

/** Las celdas de una fila de tabla: "| a | b |" → ["a", "b"]. Respeta "\|" como texto. */
function celdas(linea) {
  let contenido = linea.trim();
  if (contenido.startsWith("|")) contenido = contenido.slice(1);
  if (contenido.endsWith("|") && !contenido.endsWith("\\|")) contenido = contenido.slice(0, -1);
  return contenido.split(/(?<!\\)\|/).map((celda) => celda.trim().replaceAll("\\|", "|"));
}

function esFilaTabla(linea) {
  return linea.includes("|") && linea.trim() !== "";
}

function empiezaTabla(lineas, i) {
  return (
    esFilaTabla(lineas[i]) &&
    i + 1 < lineas.length &&
    lineas[i + 1].includes("|") &&
    PATRON_SEPARADOR_TABLA.test(lineas[i + 1])
  );
}

/** ¿Esta línea empieza un bloque distinto de un párrafo? (corta el párrafo anterior) */
function empiezaOtroBloque(lineas, i) {
  const linea = lineas[i];
  return (
    PATRON_TITULO.test(linea) ||
    PATRON_SEPARADOR.test(linea) ||
    PATRON_ITEM.test(linea) ||
    PATRON_CERCA.test(linea) ||
    empiezaTabla(lineas, i)
  );
}

/**
 * Convierte el Markdown en una lista de bloques.
 * Ejemplo: "# Hola\n\n- uno" → [{tipo:"titulo", nivel:1, …}, {tipo:"lista", items:[…]}].
 * @param {string} texto
 */
export function analizar(texto) {
  const lineas = String(texto ?? "").replace(/\r\n?/g, "\n").split("\n");
  const bloques = [];
  let i = 0;
  while (i < lineas.length) {
    const linea = lineas[i];
    if (linea.trim() === "") {
      i += 1;
      continue;
    }

    // Bloque de código: todo lo que hay entre ``` y ```, tal cual.
    if (PATRON_CERCA.test(linea)) {
      const contenido = [];
      i += 1;
      while (i < lineas.length && !PATRON_CERCA.test(lineas[i])) {
        contenido.push(lineas[i]);
        i += 1;
      }
      i += 1; // la ``` de cierre (si falta, el bloque llega hasta el final)
      bloques.push({ tipo: "codigo", texto: contenido.join("\n") });
      continue;
    }

    const titulo = PATRON_TITULO.exec(linea);
    if (titulo) {
      bloques.push({ tipo: "titulo", nivel: titulo[1].length, partes: analizarEnLinea(titulo[2]) });
      i += 1;
      continue;
    }

    if (PATRON_SEPARADOR.test(linea)) {
      bloques.push({ tipo: "separador" });
      i += 1;
      continue;
    }

    // Tabla: encabezado, línea |---|, y filas mientras sigan teniendo "|".
    if (empiezaTabla(lineas, i)) {
      const encabezado = celdas(linea);
      i += 2;
      const filas = [];
      while (i < lineas.length && esFilaTabla(lineas[i])) {
        // Cada fila con el mismo número de celdas que el encabezado.
        const fila = celdas(lineas[i]).slice(0, encabezado.length);
        while (fila.length < encabezado.length) fila.push("");
        filas.push(fila.map(analizarEnLinea));
        i += 1;
      }
      bloques.push({ tipo: "tabla", encabezado: encabezado.map(analizarEnLinea), filas });
      continue;
    }

    // Lista: ítems seguidos; la sangría (cada 2 espacios) da el nivel. Una línea con
    // sangría y sin viñeta continúa el ítem anterior.
    if (PATRON_ITEM.test(linea)) {
      const items = [];
      while (i < lineas.length) {
        const item = PATRON_ITEM.exec(lineas[i]);
        if (item) {
          items.push({
            nivel: Math.floor(item[1].replaceAll("\t", "  ").length / 2),
            ordenada: /^\d/.test(item[2]),
            partes: analizarEnLinea(item[3]),
          });
        } else if (/^\s+\S/.test(lineas[i]) && items.length > 0) {
          const ultimo = items[items.length - 1];
          ultimo.partes.push({ tipo: "salto", texto: "" }, ...analizarEnLinea(lineas[i].trim()));
        } else {
          break;
        }
        i += 1;
      }
      // El nivel más bajo pasa a ser 0 (por si toda la lista viene con sangría).
      const minimo = Math.min(...items.map((item) => item.nivel));
      items.forEach((item) => {
        item.nivel -= minimo;
      });
      bloques.push({ tipo: "lista", items });
      continue;
    }

    // Párrafo: líneas seguidas hasta una en blanco o hasta que empiece otro bloque.
    const contenido = [];
    while (i < lineas.length && lineas[i].trim() !== "" && !empiezaOtroBloque(lineas, i)) {
      contenido.push(lineas[i]);
      i += 1;
    }
    bloques.push({ tipo: "parrafo", partes: analizarLineas(contenido) });
  }
  return bloques;
}

// --- 2. Construir -----------------------------------------------------------------------

/** Agrega las partes de una línea al elemento padre, cada una con su etiqueta. */
function agregarEnLinea(doc, padre, partes) {
  for (const parte of partes) {
    if (parte.tipo === "salto") {
      padre.appendChild(doc.createElement("br"));
      continue;
    }
    const etiqueta = { negrita: "strong", cursiva: "em", codigo: "code" }[parte.tipo];
    if (etiqueta) {
      const elemento = doc.createElement(etiqueta);
      elemento.textContent = parte.texto;
      padre.appendChild(elemento);
    } else {
      padre.appendChild(doc.createTextNode(parte.texto));
    }
  }
}

/** Una lista con sublistas, según el nivel de cada ítem. */
function construirLista(doc, items) {
  const raiz = doc.createElement(items[0].ordenada ? "ol" : "ul");
  const pila = [raiz]; // las listas abiertas, de afuera hacia adentro
  let ultimoItem = null;
  for (const item of items) {
    // Un ítem puede bajar a lo sumo un nivel más que el anterior.
    const nivel = Math.min(item.nivel, pila.length);
    while (pila.length - 1 > nivel) pila.pop();
    if (nivel === pila.length && ultimoItem) {
      const sublista = doc.createElement(item.ordenada ? "ol" : "ul");
      ultimoItem.appendChild(sublista);
      pila.push(sublista);
    }
    const elemento = doc.createElement("li");
    agregarEnLinea(doc, elemento, item.partes);
    pila[pila.length - 1].appendChild(elemento);
    ultimoItem = elemento;
  }
  return raiz;
}

function construirTabla(doc, bloque) {
  // La tabla va dentro de un contenedor que se desplaza de lado si es muy ancha.
  const contenedor = doc.createElement("div");
  contenedor.className = "tabla-contenedor";
  const tabla = doc.createElement("table");
  const cabeza = doc.createElement("thead");
  const filaCabeza = doc.createElement("tr");
  for (const partes of bloque.encabezado) {
    const celda = doc.createElement("th");
    agregarEnLinea(doc, celda, partes);
    filaCabeza.appendChild(celda);
  }
  cabeza.appendChild(filaCabeza);
  tabla.appendChild(cabeza);
  const cuerpo = doc.createElement("tbody");
  for (const fila of bloque.filas) {
    const elementoFila = doc.createElement("tr");
    for (const partes of fila) {
      const celda = doc.createElement("td");
      agregarEnLinea(doc, celda, partes);
      elementoFila.appendChild(celda);
    }
    cuerpo.appendChild(elementoFila);
  }
  tabla.appendChild(cuerpo);
  contenedor.appendChild(tabla);
  return contenedor;
}

/**
 * Crea los elementos de los bloques dentro de un fragmento (aún fuera de la página).
 * @param {ReturnType<typeof analizar>} bloques
 * @param {Document} doc  el `document` del navegador (las pruebas pasan uno de mentira)
 */
export function construir(bloques, doc) {
  const fragmento = doc.createDocumentFragment();
  for (const bloque of bloques) {
    let elemento;
    if (bloque.tipo === "titulo") {
      // Los títulos del agente van de h3 a h6: h1 y h2 son de la página.
      elemento = doc.createElement(`h${Math.min(bloque.nivel + 2, 6)}`);
      agregarEnLinea(doc, elemento, bloque.partes);
    } else if (bloque.tipo === "separador") {
      elemento = doc.createElement("hr");
    } else if (bloque.tipo === "codigo") {
      elemento = doc.createElement("pre");
      const codigo = doc.createElement("code");
      codigo.textContent = bloque.texto;
      elemento.appendChild(codigo);
    } else if (bloque.tipo === "tabla") {
      elemento = construirTabla(doc, bloque);
    } else if (bloque.tipo === "lista") {
      elemento = construirLista(doc, bloque.items);
    } else {
      elemento = doc.createElement("p");
      agregarEnLinea(doc, elemento, bloque.partes);
    }
    fragmento.appendChild(elemento);
  }
  return fragmento;
}
