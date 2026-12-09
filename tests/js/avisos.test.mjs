// Pruebas de web/avisos.js (D140). Se corren con:
//   node --test "tests/js/*.test.mjs"

import assert from "node:assert/strict";
import { test } from "node:test";

import { duracion, textoConversacionPerdida } from "../../web/avisos.js";

test("duracion en horas o minutos", () => {
  assert.equal(duracion(120), "2 horas");
  assert.equal(duracion(60), "1 hora");
  assert.equal(duracion(90), "90 minutos");
  assert.equal(duracion(1), "1 minuto");
});

test("si cambió el id del servidor, dice que se reinició (no que venció)", () => {
  const texto = textoConversacionPerdida({
    instanciaDeLaSesion: "aaaa",
    instanciaActual: "bbbb",
    minutos: 120,
    mensajePerdido: true,
  });
  assert.match(texto, /El servidor se reinició/);
  assert.match(texto, /buzón y el maestro como al principio/);
  assert.match(texto, /Su último mensaje no se atendió/);
  assert.doesNotMatch(texto, /venció/);
});

test("si el id es el mismo, dice que venció y cuánto tiempo sin uso", () => {
  const texto = textoConversacionPerdida({
    instanciaDeLaSesion: "aaaa",
    instanciaActual: "aaaa",
    minutos: 120,
    mensajePerdido: false,
  });
  assert.match(texto, /venció tras 2 horas sin uso/);
  assert.match(texto, /Lo que escriba ahora empieza una conversación nueva/);
  assert.doesNotMatch(texto, /reinició/);
});

test("si el servidor no respondió, no adivina la causa", () => {
  const texto = textoConversacionPerdida({
    instanciaDeLaSesion: "aaaa",
    instanciaActual: null,
    minutos: 0,
    mensajePerdido: false,
  });
  assert.match(texto, /ya no existe en el servidor/);
  assert.doesNotMatch(texto, /reinició|venció/);
});
