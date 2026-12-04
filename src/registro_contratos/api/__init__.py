"""La API HTTP del agente (Paso 16): la puerta por la que el front (Paso 17) habla con él.

- app.py: las rutas y el manejo de errores en español.
- esquemas.py: la forma de lo que entra y sale (claves en inglés, D91).
- sesiones.py: las conversaciones abiertas, en memoria, con límite y vencimiento (D94).

La API no tiene lógica de negocio: recibe el pedido, se lo pasa al agente (Agente.responder
o Agente.resolver) y devuelve lo que pasó. El dominio no importa nada de aquí.
"""
