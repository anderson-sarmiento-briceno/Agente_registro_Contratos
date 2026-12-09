// Textos de aviso de la página (D140). Solo arman texto: no tocan la pantalla, así se
// pueden probar con Node (tests/js/avisos.test.mjs) sin navegador.

/** "2 horas", "1 hora", "90 minutos": cuánto tiempo sin uso hace vencer una conversación. */
export function duracion(minutos) {
  if (minutos > 0 && minutos % 60 === 0) {
    const horas = minutos / 60;
    return horas === 1 ? "1 hora" : `${horas} horas`;
  }
  return minutos === 1 ? "1 minuto" : `${minutos} minutos`;
}

/**
 * Qué decirle a la analista cuando el servidor responde "esa conversación no existe".
 *
 * Las conversaciones viven en la memoria del servidor (D94). Se pierden por dos causas, y
 * cada una se explica distinto:
 *   - el servidor se reinició (por ejemplo, una actualización de la demo en línea): el id
 *     de arranque guardado con la conversación ya no es el del servidor;
 *   - venció: el id es el mismo, pero pasó el tiempo sin uso (API_MINUTOS_SESION).
 *
 * @param {object} datos
 * @param {string|null} datos.instanciaDeLaSesion id del servidor cuando empezó la conversación
 * @param {string|null} datos.instanciaActual id del servidor ahora (null si no respondió)
 * @param {number} datos.minutos minutos sin uso para vencer (0 si no se sabe)
 * @param {boolean} datos.mensajePerdido true si el último mensaje de la analista no se atendió
 */
export function textoConversacionPerdida({
  instanciaDeLaSesion,
  instanciaActual,
  minutos,
  mensajePerdido,
}) {
  let causa;
  if (instanciaDeLaSesion && instanciaActual && instanciaDeLaSesion !== instanciaActual) {
    causa =
      "El servidor se reinició y esta conversación se perdió: el agente ya no recuerda lo de " +
      "arriba. En la demo en línea, un reinicio también deja el buzón y el maestro como al " +
      "principio.";
  } else if (instanciaDeLaSesion && instanciaActual && minutos > 0) {
    causa =
      `Esta conversación venció tras ${duracion(minutos)} sin uso: el agente ya no recuerda ` +
      "lo de arriba. Lo que ya quedó registrado se conserva.";
  } else {
    causa = "Esta conversación ya no existe en el servidor: el agente ya no recuerda lo de arriba.";
  }
  const siguiente = mensajePerdido
    ? " Su último mensaje no se atendió: escríbalo de nuevo, con el contexto que necesite, y " +
      "empezará una conversación nueva."
    : " Lo que escriba ahora empieza una conversación nueva.";
  return causa + siguiente;
}
