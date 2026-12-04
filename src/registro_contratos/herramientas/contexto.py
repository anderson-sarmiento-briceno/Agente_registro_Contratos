"""El contexto que recibe cada herramienta: dónde están los archivos, qué día es "hoy"
y de qué sesión viene la llamada.

Por qué existe: las herramientas no leen variables globales ni el reloj por su cuenta.
Todo lo que depende del entorno entra por aquí, y así las pruebas y la demo pueden fijar
la fecha (RN8) o usar una carpeta temporal en lugar de la real.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from registro_contratos.config import RAIZ_PROYECTO
from registro_contratos.dominio.lectura import CARPETA_DATOS
from registro_contratos.dominio.reglas import Reglas, ReglasInvalidas, cargar_reglas, ruta_reglas
from registro_contratos.herramientas.errores import ErrorHerramienta, RutaNoPermitida

CARPETA_SALIDA = "out"
ARCHIVO_LOG = "log.jsonl"


@dataclass(frozen=True)
class Aprobacion:
    """La aprobación de la persona para UNA ejecución de una herramienta con
    `requiere_confirmacion` (Paso 14, D77): qué herramienta y con qué argumentos exactos.

    La pone el servidor cuando la analista pulsa Aprobar, justo antes de ejecutar. La
    herramienta la revisa y la gasta: sirve una sola vez y solo para esos argumentos."""

    herramienta: str
    argumentos: Mapping[str, object]


@dataclass
class Contexto:
    raiz: Path  # raíz del proyecto (o una copia temporal en las pruebas)
    hoy: date  # fecha de referencia inyectada (RN8): las pruebas usan 2026-09-03
    sesion_id: str | None = None  # la conversación que llamó (None en la demo)
    # Carpeta de salida. Por defecto <raiz>/out; en el despliegue cada conversación
    # tendrá la suya (Paso 20).
    carpeta_out: Path | None = None
    # Nombres de personas que nunca deben quedar en el log (por ejemplo, los
    # representantes legales que encuentre la extracción). Se van agregando.
    nombres_sensibles: set[str] = field(default_factory=set)
    # Quién está trabajando: queda en cada confirmación (HU-4). Lo pone la sesión (D81):
    # en el chat, la opción --usuario; en la web, el servidor. Nunca el modelo.
    usuario: str = "analista"
    # La aprobación vigente para la próxima herramienta con `requiere_confirmacion` (D77).
    # Casi siempre None: solo existe durante la ejecución que la analista aprobó.
    aprobacion: Aprobacion | None = None
    # El reloj para el momento exacto del historial. Se inyecta, igual que `hoy`, para que
    # las pruebas y la demo puedan fijarlo y obtener siempre el mismo resultado.
    reloj: Callable[[], datetime] = field(default=lambda: datetime.now(UTC), repr=False)
    # Las reglas de config/reglas.yaml, cargadas la primera vez que se piden (ver reglas()).
    _reglas: Reglas | None = field(default=None, init=False, repr=False)

    def reglas(self) -> Reglas:
        """Las reglas del negocio. Se leen una sola vez por contexto. Si el archivo está mal
        escrito, la herramienta que las pidió falla con un mensaje claro (no con un error
        técnico), y ese mensaje dice qué corregir en config/reglas.yaml."""
        if self._reglas is None:
            try:
                self._reglas = cargar_reglas(ruta_reglas(self.raiz))
            except ReglasInvalidas as error:
                raise ErrorHerramienta(str(error)) from error
        return self._reglas

    @property
    def carpeta_datos(self) -> Path:
        return self.raiz / CARPETA_DATOS

    @property
    def carpeta_salida(self) -> Path:
        return self.carpeta_out if self.carpeta_out is not None else self.raiz / CARPETA_SALIDA

    @property
    def ruta_log(self) -> Path:
        return self.ruta_out(ARCHIVO_LOG)

    def ruta_datos(self, *partes: str) -> Path:
        """Ruta dentro de datos/ (para leer). Rechaza cualquier ruta que se salga."""
        return _dentro_de(self.carpeta_datos, partes)

    def ruta_out(self, *partes: str) -> Path:
        """Ruta dentro de out/ (para escribir). Rechaza cualquier ruta que se salga."""
        return _dentro_de(self.carpeta_salida, partes)


def _dentro_de(base: Path, partes: tuple[str, ...]) -> Path:
    """Une las partes a la carpeta base y verifica que el resultado siga dentro de ella.

    Protección contra "path traversal": un argumento como "../../Windows" o "C:/x"
    podría apuntar fuera del proyecto. resolve() calcula la ruta real (quita los '..'
    y sigue los accesos directos) y luego se comprueba que siga dentro de la base."""
    base_real = base.resolve()
    ruta = base_real.joinpath(*partes).resolve()
    if not ruta.is_relative_to(base_real):
        raise RutaNoPermitida(f"la ruta «{'/'.join(partes)}» se sale de la carpeta {base.name}/")
    return ruta


def contexto_por_defecto(hoy: date | None = None, sesion_id: str | None = None) -> Contexto:
    """Contexto sobre el proyecto real. Sin fecha, usa la de hoy del equipo."""
    return Contexto(raiz=RAIZ_PROYECTO, hoy=hoy or date.today(), sesion_id=sesion_id)
