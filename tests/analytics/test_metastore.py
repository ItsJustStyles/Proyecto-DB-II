"""Verificaciones del Hive Metastore (equivalente a test_metastore.ps1).

La base de prueba se crea antes del reinicio compartido y se borra siempre al
final del modulo, aunque alguna verificacion falle.
"""
from pathlib import Path

import pytest

from tests.analytics.comun import spark_metastore
from tests.utils import compose

URI_METASTORE = "thrift://hive-metastore:9083"
BASE_PRUEBA = "prueba_metastore"
USUARIO_DB = "metastore"
NOMBRE_DB = "metastore"

pytestmark = pytest.mark.analytics


@pytest.fixture(scope="module", autouse=True)
def limpiar_base_prueba():
    yield
    spark_metastore("borrar")


def test_1_metastore_db_sano():
    assert compose.esperar_sano("metastore_db"), "metastore_db no esta sano"


def test_2_hive_metastore_sano():
    assert compose.esperar_sano("hive_metastore"), "hive_metastore no esta sano (9083)"


def test_3_esquema_de_hive_existe_en_postgresql():
    r = compose.psql(
        "metastore_db",
        "select count(*) from information_schema.tables "
        "where table_name in ('DBS','TBLS','PARTITIONS');",
        usuario=USUARIO_DB,
        base=NOMBRE_DB,
    )
    assert r.stdout.strip() == "3", f"Tablas encontradas: {r.stdout.strip()}"


def test_4_el_metastore_escribe_en_el_volumen_compartido():
    r = compose.exec_en(
        "hive_metastore",
        "bash",
        "-c",
        "touch /datos/.prueba_metastore && rm /datos/.prueba_metastore",
    )
    assert r.returncode == 0, (r.stderr or "")[-800:]


def test_5_spark_registra_una_base_en_el_metastore():
    r = spark_metastore("crear")
    assert r["codigo"] == 0 and "OK crear" in r["salida"], r["salida"][-1500:]


def test_6_la_base_queda_guardada_en_postgresql():
    r = compose.psql(
        "metastore_db",
        f'select count(*) from "DBS" where "NAME" = \'{BASE_PRUEBA}\';',
        usuario=USUARIO_DB,
        base=NOMBRE_DB,
    )
    assert r.stdout.strip() == "1", f"Filas: {r.stdout.strip()}"


def test_7a_los_servicios_vuelven_a_estar_sanos(reinicio_compartido):
    estados = compose.servicios_sanos("metastore_db", "hive_metastore")
    assert all(estados.values()), estados


def test_7b_una_sesion_nueva_sigue_viendo_la_base(reinicio_compartido):
    r = spark_metastore("verificar")
    assert r["codigo"] == 0 and "OK verificar" in r["salida"], r["salida"][-1500:]


def test_8_limpieza_de_la_base_de_prueba():
    r = spark_metastore("borrar")
    assert r["codigo"] == 0, r["salida"][-1500:]
