"""Verificaciones del Spark Thrift Server (equivalente a test_thrift_server.ps1).

Los pasos 1-5 son de solo lectura; 6-8 comparten el reinicio de la sesion.
"""
import re

import pytest

from tests.utils import compose

DW_DATABASE = "medicitas_dw"
TABLAS = (
    "fact_cita",
    "dim_clinica",
    "dim_fecha",
    "dim_profesional",
    "dim_servicio",
    "etl_control_cargas",
)

pytestmark = pytest.mark.analytics


@pytest.fixture(scope="module")
def sesion_inicial():
    """Las verificaciones 3-5 comparten una sola sesion Beeline (una JVM)."""
    compose.requiere_servicios("hive_metastore", "spark-thrift-server")
    return compose.beeline(
        f"SHOW DATABASES; SHOW TABLES IN {DW_DATABASE}; "
        f"SELECT CONCAT('__COUNT__=', COUNT(*)) FROM {DW_DATABASE}.fact_cita;"
    )


def test_1_hive_metastore_sano():
    assert compose.esperar_sano("hive_metastore"), "hive_metastore no esta sano"


def test_2_spark_thrift_server_sano():
    assert compose.esperar_sano(
        "spark-thrift-server"
    ), "spark-thrift-server no esta sano en el puerto 10000"


def test_3_sesion_beeline_nueva_encuentra_la_base(sesion_inicial):
    assert sesion_inicial["codigo"] == 0, sesion_inicial["salida"][-1500:]
    assert re.search(
        rf"^{re.escape(DW_DATABASE)}\s*$", sesion_inicial["salida"], re.MULTILINE
    ), sesion_inicial["salida"][-1500:]


def test_4_la_sesion_encuentra_las_seis_tablas(sesion_inicial):
    salida = sesion_inicial["salida"]
    visibles = [
        t
        for t in TABLAS
        if re.search(rf"^{re.escape(DW_DATABASE)},{re.escape(t)},", salida, re.MULTILINE)
    ]
    assert sesion_inicial["codigo"] == 0 and len(visibles) == len(TABLAS), salida[-1500:]


def test_5_fact_cita_es_consultable_y_contiene_hechos(sesion_inicial):
    match = re.search(r"__COUNT__=(\d+)", sesion_inicial["salida"])
    assert sesion_inicial["codigo"] == 0 and match and int(match.group(1)) > 0, (
        "Conteo obtenido: " + (match.group(1) if match else "ninguno")
    )


def test_6_metastore_sano_tras_reiniciarse(reinicio_compartido):
    assert compose.servicios_sanos("hive_metastore")["hive_metastore"]


def test_7_spark_thrift_sano_tras_reiniciarse(reinicio_compartido):
    assert compose.servicios_sanos("spark-thrift-server")["spark-thrift-server"]


def test_8_sesion_nueva_conserva_tablas_y_hechos(reinicio_compartido):
    r = compose.beeline(
        f"SHOW TABLES IN {DW_DATABASE}; "
        f"SELECT CONCAT('__COUNT__=', COUNT(*)) FROM {DW_DATABASE}.fact_cita;"
    )
    match = re.search(r"__COUNT__=(\d+)", r["salida"])
    despues = int(match.group(1)) if match else -1
    assert (
        r["codigo"] == 0
        and "fact_cita" in r["salida"]
        and despues == reinicio_compartido["hechos"]
    ), (
        f"Conteo antes: {reinicio_compartido['hechos']}; conteo despues: {despues}\n"
        f"{r['salida'][-1500:]}"
    )
