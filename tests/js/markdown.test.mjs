// Pruebas de web/markdown.js (Paso 17, D105). Se corren con:
//   node --test "tests/js/*.test.mjs"
//
// Node no tiene navegador, así que `construir` se prueba con un `document` de mentira que
// solo sabe crear elementos y nodos de texto. Si markdown.js intentara usar innerHTML, el
// documento de mentira lo detectaría (lanza un error).

import assert from "node:assert/strict";
import { test } from "node:test";

import { analizar, analizarEnLinea, construir } from "../../web/markdown.js";

// --- Un document de mentira -------------------------------------------------------------
class Nodo {
  constructor(etiqueta) {
    this.etiqueta = etiqueta;
    this.hijos = [];
    this.texto = "";
    this.className = "";
  }
  appendChild(hijo) {
    this.hijos.push(hijo);
    return hijo;
  }
  set textContent(valor) {
    this.hijos = [];
    this.texto = String(valor);
  }
  set innerHTML(_valor) {
    throw new Error("markdown.js no debe usar innerHTML");
  }
  /** Forma corta para comparar: "p[Hola ,strong[4]]". */
  get resumen() {
    if (this.etiqueta === "#texto") return this.texto;
    const contenido = [this.texto, ...this.hijos.map((h) => h.resumen)].filter(Boolean);
    return `${this.etiqueta}[${contenido.join(",")}]`;
  }
}

const documentoFalso = {
  createElement: (etiqueta) => new Nodo(etiqueta),
  createDocumentFragment: () => new Nodo("#fragmento"),
  createTextNode: (texto) => Object.assign(new Nodo("#texto"), { texto }),
};

function html(markdown) {
  return construir(analizar(markdown), documentoFalso).hijos.map((h) => h.resumen);
}

// --- En línea ---------------------------------------------------------------------------
test("negrita, cursiva y código en una línea", () => {
  assert.deepEqual(analizarEnLinea("Hay **4** campos en *revisión* para `msg-006`."), [
    { tipo: "texto", texto: "Hay " },
    { tipo: "negrita", texto: "4" },
    { tipo: "texto", texto: " campos en " },
    { tipo: "cursiva", texto: "revisión" },
    { tipo: "texto", texto: " para " },
    { tipo: "codigo", texto: "msg-006" },
    { tipo: "texto", texto: "." },
  ]);
});

test("un asterisco suelto no es cursiva", () => {
  assert.deepEqual(analizarEnLinea("2 * 3 * 4"), [{ tipo: "texto", texto: "2 * 3 * 4" }]);
});

// --- Bloques ----------------------------------------------------------------------------
test("la tabla del resumen del buzón", () => {
  const texto = [
    "| Mensaje | Clasificación | Acción |",
    "|---|:---:|---|",
    "| msg-001 | nuevo | registrado como **CT-2026-015** |",
    "| msg-005 | rechazado |",
  ].join("\n");
  const [tabla] = analizar(texto);
  assert.equal(tabla.tipo, "tabla");
  assert.equal(tabla.encabezado.length, 3);
  assert.equal(tabla.filas.length, 2);
  assert.deepEqual(tabla.filas[0][2], [
    { tipo: "texto", texto: "registrado como " },
    { tipo: "negrita", texto: "CT-2026-015" },
  ]);
  assert.deepEqual(tabla.filas[1][2], []); // la celda que faltaba queda vacía
});

test("una barra escapada dentro de una celda es texto", () => {
  const [tabla] = analizar("| a | b |\n|---|---|\n| x \\| y | z |");
  assert.deepEqual(tabla.filas[0][0], [{ tipo: "texto", texto: "x | y" }]);
});

test("listas con sangría y numeradas", () => {
  const [lista] = analizar("- msg-006\n  - valor\n  - fecha_fin\n- msg-005");
  assert.deepEqual(
    lista.items.map((item) => [item.nivel, item.partes[0].texto]),
    [
      [0, "msg-006"],
      [1, "valor"],
      [1, "fecha_fin"],
      [0, "msg-005"],
    ],
  );
  const [numerada] = analizar("1. uno\n2. dos");
  assert.equal(numerada.items[0].ordenada, true);
});

test("títulos, párrafos, separador y código", () => {
  const bloques = analizar("## Alertas\nUna línea\notra línea\n\n---\n```\n| no es tabla |\n```");
  assert.deepEqual(
    bloques.map((b) => b.tipo),
    ["titulo", "parrafo", "separador", "codigo"],
  );
  assert.equal(bloques[0].nivel, 2);
  assert.equal(bloques[3].texto, "| no es tabla |");
});

test("un párrafo se corta cuando empieza una lista", () => {
  const bloques = analizar("Campos en revisión:\n- valor\n- fecha_fin");
  assert.deepEqual(
    bloques.map((b) => b.tipo),
    ["parrafo", "lista"],
  );
});

test("texto vacío o nulo no da bloques", () => {
  assert.deepEqual(analizar(""), []);
  assert.deepEqual(analizar(null), []);
});

// --- Construir --------------------------------------------------------------------------
test("construir arma los elementos esperados", () => {
  assert.deepEqual(html("# Resumen\nHay **4** campos"), ["h3[Resumen]", "p[Hay ,strong[4], campos]"]);
  assert.deepEqual(html("- a\n  - b\n- c"), ["ul[li[a,ul[li[b]]],li[c]]"]);
  assert.deepEqual(html("| a |\n|---|\n| b |"), [
    "div[table[thead[tr[th[a]]],tbody[tr[td[b]]]]]",
  ]);
});

test("el HTML de una respuesta se muestra como texto, nunca se ejecuta", () => {
  const malicioso = '<img src=x onerror="alert(1)"> y <script>robar()</script>';
  assert.deepEqual(html(malicioso), [`p[${malicioso}]`]);
  assert.deepEqual(html("**<b>hola</b>**"), ["p[strong[<b>hola</b>]]"]);
});

test("un enlace no se vuelve clicable", () => {
  assert.deepEqual(html("[aquí](https://ejemplo.com)"), ["p[[aquí](https://ejemplo.com)]"]);
});
