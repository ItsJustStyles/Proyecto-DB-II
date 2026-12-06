"""Fixtures compartidas de las pruebas de analitica.

El reinicio de servicios es caro (Spark Thrift tarda hasta ~60 s en volver a
estar sano), asi que se hace una sola vez por sesion. La foto "antes" se toma
inmediatamente antes de reiniciar y los tres modulos comparan contra ella.
"""
import pytest

from tests.analytics.comun import DW_DATABASE, contar_hechos, spark_metastore
from tests.utils import compose

# Orden explicito: primero los modulos que comparan contra la foto previa al
# reinicio compartido y despues los que mutan el warehouse (pipeline agrega
# hechos y romperia la comparacion de conteos del Thrift Server).
ORDEN_ANALITICA = {
    "test_ca1_instalacion": 0,
    "test_metastore": 1,
    "test_thrift_server": 2,
    "test_extract": 3,
    "test_indicadores": 4,
    "test_pipeline": 5,
}


def pytest_collection_modifyitems(config, items):
    posiciones = {id(item): i for i, item in enumerate(items)}

    def clave(item):
        nombre = item.module.__name__.rsplit(".", 1)[-1]
        return (ORDEN_ANALITICA.get(nombre, 90), posiciones[id(item)])

    items.sort(key=clave)



@pytest.fixture(scope="session")
def reinicio_compartido():
    """Reinicia una sola vez metastore y thrift server y entrega la foto previa."""
    compose.requiere_servicios("metastore_db", "hive_metastore", "spark-thrift-server")
    if not compose.esperar_sano("metastore_db", "hive_metastore", "spark-thrift-server"):
        pytest.fail("El metastore o el Thrift Server no estaban sanos antes de reiniciar")

    # La base de prueba debe existir antes del reinicio para que la verificacion
    # de persistencia del metastore (test_metastore 7b) tenga sentido.
    spark_metastore("crear")

    r = compose.beeline(f"SHOW TABLES IN {DW_DATABASE};")
    antes = {
        "tablas": r["salida"] if r["codigo"] == 0 else "",
        "codigo_tablas": r["codigo"],
        "hechos": contar_hechos(),
    }

    compose.reiniciar("metastore_db")
    compose.reiniciar("hive_metastore")
    compose.reiniciar("spark-thrift-server")
    return antes
