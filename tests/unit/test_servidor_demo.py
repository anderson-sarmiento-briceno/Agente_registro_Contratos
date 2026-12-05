"""Pruebas del servidor de demostración (Paso 17, D106): el guion de la sección 19 del plan,
recorrido por la API como lo haría la página, deja el MISMO maestro que la demo sin modelo.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from registro_contratos.config import RAIZ_PROYECTO

MAESTRO_ESPERADO = RAIZ_PROYECTO / "tests" / "golden" / "demo" / "maestro-contratos.csv"


@pytest.fixture(scope="module")
def servidor_demo() -> ModuleType:
    """Carga scripts/servidor_demo.py como módulo (scripts/ no es un paquete)."""
    ruta = RAIZ_PROYECTO / "scripts" / "servidor_demo.py"
    spec = importlib.util.spec_from_file_location("servidor_demo", ruta)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _herramientas(turno: dict[str, object]) -> list[object]:
    llamadas = turno["tool_calls"]
    assert isinstance(llamadas, list)
    return [llamada["tool"] for llamada in llamadas]


def test_el_guion_de_la_seccion_19_de_punta_a_punta(
    servidor_demo: ModuleType, raiz_copia: Path
) -> None:
    cliente = TestClient(servidor_demo.armar_app(raiz_copia))
    salud = cliente.get("/api/health").json()
    assert (salud["demo"], salud["provider"], salud["llm_disponible"]) == (
        True,
        "demostracion",
        True,
    )

    # 1. El buzón: 6 mensajes procesados y la tabla del resumen.
    primero = cliente.post("/api/chat", json={"message": "Procesa el buzón"}).json()
    sesion_id = primero["session_id"]
    assert _herramientas(primero)[0] == "contratos_leer_buzon"
    assert _herramientas(primero)[-1] == "contratos_alertas"
    assert len(primero["tool_calls"]) == 18  # como en la demo sin modelo, antes de confirmar
    assert "| msg-006 | nuevo |" in primero["reply"]
    assert primero["warnings"] == []  # todo lo que dice el guion salió de las herramientas
    assert primero["needs_confirmation"] is False

    # 2. "confirmo…": 4 tarjetas.
    segundo = cliente.post(
        "/api/chat",
        json={"session_id": sesion_id, "message": "confirmo el valor 0 y la fecha fin 2027-08-31"},
    ).json()
    assert [t["id"] for t in segundo["confirmations"]] == ["conf-1", "conf-2", "conf-3", "conf-4"]

    # 3. Los 4 botones Aprobar: el último registra msg-006 y actualiza las alertas.
    for confirmacion_id in ("conf-1", "conf-2", "conf-3", "conf-4"):
        ultimo = cliente.post(
            f"/api/confirmations/{confirmacion_id}",
            json={"session_id": sesion_id, "approve": True},
        ).json()
    assert _herramientas(ultimo) == [
        "contratos_confirmar_campo",
        "contratos_registrar",
        "contratos_alertas",
    ]
    assert [ll["status"] for ll in ultimo["tool_calls"]] == ["ok", "ok", "ok"]

    # El maestro queda IGUAL al de la demo sin modelo (tests/golden/demo/).
    maestro = (
        raiz_copia / "out" / "demo-web" / "sesiones" / sesion_id / "sharepoint"
        / "maestro-contratos.csv"
    )
    assert maestro.read_bytes() == MAESTRO_ESPERADO.read_bytes()

    # Después del guion, el modelo de mentira lo dice en vez de fallar.
    fin = cliente.post("/api/chat", json={"session_id": sesion_id, "message": "¿algo más?"})
    assert "La demostración terminó" in fin.json()["reply"]


def test_cada_conversacion_lleva_su_propio_avance(
    servidor_demo: ModuleType, raiz_copia: Path
) -> None:
    cliente = TestClient(servidor_demo.armar_app(raiz_copia))
    una = cliente.post("/api/chat", json={"message": "Procesa el buzón"}).json()
    otra = cliente.post("/api/chat", json={"message": "Procesa el buzón"}).json()
    # Las dos empiezan por el principio del guion, cada una en su carpeta.
    assert _herramientas(una) == _herramientas(otra)
    assert una["session_id"] != otra["session_id"]
