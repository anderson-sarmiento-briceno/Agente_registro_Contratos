"""Errores esperados dentro de una herramienta."""


class ErrorHerramienta(Exception):
    """Un error ESPERADO, con un mensaje claro para la persona (en español, sin trazas).

    Dentro de una herramienta se puede lanzar para cortar el trabajo, por ejemplo:
        raise ErrorHerramienta("el mensaje msg-099 no existe en el buzón")
    El decorador @herramienta lo atrapa y lo convierte en Resultado(ok=False, error=...).
    Hacia afuera, ninguna herramienta lanza excepciones (principio 7)."""


class RutaNoPermitida(ErrorHerramienta):
    """Una ruta intentó salirse de datos/ o de out/ (por ejemplo, con '..')."""
