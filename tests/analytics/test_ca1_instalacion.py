"""Persistencia del catalogo y del warehouse tras reiniciar (CA1, E2-7, E2-11).

Equivalente a test_ca1_instalacion.ps1. Las consultas usan una sola conexion
pyhive desde el contenedor ``superset`` para agrupar varias sentencias.
"""
import pytest

from tests.analytics.comun import DW_DATABASE
from tests.utils import compose

CODIGO_PYHIVE = """
import os
from pyhive import hive

db = os.environ.get("DW_DATABASE", "medicitas_dw")
conn = hive.Connection(host="spark-thrift-server", port=10000, username="spark", database=db)
cur = conn.cursor()
cur.execute(f"SHOW TABLES IN {db}")
tablas = {r[1] for r in cur.fetchall()}
requeridas = {"fact_cita", "dim_clinica", "dim_profesional", "dim_servicio"}
faltantes = requeridas - tablas
assert not faltantes, f"Faltan tablas en {db}: {faltantes}"
conteos = {}
for t in sorted(requeridas):
    cur.execute(f"SELECT COUNT(*) FROM {db}.{t}")
    conteos[t] = cur.fetchone()[0]
print("OK_THRIFT|" + ",".join(f"{k}={v}" for k, v in conteos.items()))
conn.close()
"""

pytestmark = pytest.mark.analytics


def consultar_thrift():
    r = compose.python_en(
        "superset",
        CODIGO_PYHIVE,
        python="/app/.venv/bin/python",
        env={"DW_DATABASE": DW_DATABASE},
    )
    salida = (r.stdout or "") + (r.stderr or "")
    linea = next(
        (l.strip() for l in salida.splitlines() if l.startswith("OK_THRIFT|")), ""
    )
    return {"codigo": r.returncode, "salida": salida, "linea": linea}


@pytest.fixture(scope="module")
def consulta_antes():
    compose.requiere_servicios("hive_metastore", "spark-thrift-server", "superset")
    if not compose.esperar_sano("hive_metastore", "spark-thrift-server", "superset"):
        pytest.fail("El stack requerido por CA1 no esta sano")
    return consultar_thrift()


def test_1_metastore_thrift_y_superset_sanos():
    estados = compose.servicios_sanos(
        "hive_metastore", "spark-thrift-server", "superset"
    )
    assert all(estados.values()), estados


def test_2_dag_de_airflow_cargado():
    if not compose.servicio_arriba("airflow"):
        pytest.skip("Airflow no esta levantado; el paso 2 no aplica")
    r = compose.exec_en("airflow", "airflow", "dags", "list", timeout=180)
    salida = (r.stdout or "") + (r.stderr or "")
    assert "medicitas" in salida, salida[-1500:]


def test_3_tablas_consultables_por_nombre(consulta_antes):
    assert consulta_antes["codigo"] == 0 and consulta_antes["linea"], (
        consulta_antes["salida"][-1500:]
    )


def test_4_metastore_y_thrift_sanos_tras_reiniciar(reinicio_compartido):
    estados = compose.servicios_sanos("hive_metastore", "spark-thrift-server")
    assert all(estados.values()), estados


def test_5_sesion_nueva_conserva_tablas_y_conteos(consulta_antes, reinicio_compartido):
    despues = consultar_thrift()
    assert despues["codigo"] == 0 and despues["linea"] == consulta_antes["linea"], (
        f"{consulta_antes['linea']} vs {despues['linea']}"
    )
