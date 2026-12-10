"""Evaluaciones del agente con el modelo real (Paso 18).

Una evaluación es una "prueba" de comportamiento: una conversación guionada (escenario) se
corre sobre una COPIA de datos/, con fecha fija, y al final el CÓDIGO revisa qué pasó
(archivos, herramientas, tarjetas y texto). Nadie tiene que leer las respuestas para dar
el veredicto.

- datos.py: la copia de trabajo y el correo malicioso msg-007 (D113);
- guiones.py: lo que "decide" el modelo falso en cada escenario (bueno y malo, D111);
- ejecutor.py: corre un escenario y guarda lo que pasó (Corrida);
- criterios.py: las revisiones, obligatorias o deseables (D108);
- escenarios.py: E1 a E8, y E9 a E11 con los casos del piloto (Paso 22);
- reporte.py: el reporte en Markdown y JSON (D112).

Lo corre scripts/evaluar.py. Con el modelo real GASTA DINERO: se corre con aprobación.
"""
