"""Extracción de los datos de un contrato u otrosí, con confianza por campo (Paso 6).

Piezas (cada una busca un tipo de dato en el texto):
- confianza.py  qué es un campo extraído y cuánta confianza da cada método
- fechas.py     fechas en palabras ("quince (15) de agosto de 2026") y plazos en meses
- valores.py    cifras con punto o coma de miles, moneda, valor indeterminado
- partes.py     las dos partes del contrato: cuál es el cliente, su NIT y su país
- polizas.py    si exige póliza, de qué tipo y si es condicional
- extractor.py  junta todo y arma el ContratoExtraido

Regla de oro: si un dato no está en el texto, el campo queda vacío con confianza 0.
Nunca se inventa un valor (principio 2).
"""
