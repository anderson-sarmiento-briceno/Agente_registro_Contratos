"""Hablar con el modelo de lenguaje detrás de una interfaz propia (Paso 11).

- tipos.py: nuestros mensajes, bloques, respuesta y error (no dependen de ningún proveedor).
- adaptador.py: el Protocol AdaptadorLLM y las definiciones de herramientas para el modelo.
- proveedor_anthropic.py: la implementación con el SDK oficial de Anthropic.
- falso.py: un modelo de guion, gratis y sin red, para las pruebas.
"""
