"""Agente "Registro de Contratos Vigentes".

Paquete principal. Las capas (se crean paso a paso, ver SOLUCION.md):
- dominio/       reglas y datos, sin LLM ni HTTP
- herramientas/  envuelven el dominio y devuelven siempre un Resultado
- agente/        ciclo, prompt y adaptador del modelo
- api/           transporte HTTP
"""

__version__ = "0.1.0"
