"""Pruebas de seguridad y aislamiento de Superset (E2-10, CA1, CA7).

Una prueba de pytest por verificacion; las sesiones, los datasets y las
comprobaciones viven en ``verificar_superset_seguridad.py``.
"""
import pytest

from tests.utils import compose
from verificar_superset_seguridad import VERIFICACIONES, Contexto

pytestmark = [pytest.mark.superset, pytest.mark.destructivo, pytest.mark.lento]


@pytest.fixture(scope="module")
def contexto():
    compose.requiere_servicios("superset")
    return Contexto()


@pytest.mark.parametrize(
    "nombre, chequeo",
    VERIFICACIONES,
    ids=[nombre for nombre, _ in VERIFICACIONES],
)
def test_seguridad_superset(nombre, chequeo, contexto):
    chequeo(contexto)
