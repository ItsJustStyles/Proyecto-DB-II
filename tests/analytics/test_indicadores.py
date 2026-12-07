"""Indicadores y conciliacion en Superset (E2-9, CA6).

Equivalente a test_indicadores.ps1: ejecuta verificar_indicadores.py en
etl-worker y conciliar_superset.py en el host.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.analytics.comun import URI_METASTORE
from tests.utils import compose

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT_IND = RAIZ / "tests" / "analytics" / "indicadores" / "verificar_indicadores.py"
SCRIPT_SUP = RAIZ / "tests" / "analytics" / "indicadores" / "conciliar_superset.py"
SQL_DIR = "/tmp/sql_ca6"
PRUEBA_DIR = "/tmp/prueba_ca6"
CONTENEDOR_ETL = "medicitas_etl_runner"

pytestmark = [pytest.mark.analytics, pytest.mark.destructivo, pytest.mark.lento]


def _fallas(texto):
    return [l for l in texto.splitlines() if l.startswith("[FALLA]")]


def test_indicadores_y_conciliacion():
    compose.requiere_servicios("hive_metastore", "etl-worker")
    compose.exec_en("etl-worker", "mkdir", "-p", SQL_DIR, PRUEBA_DIR)

    for origen, destino in (
        (RAIZ / "analytics" / "sql", f"{CONTENEDOR_ETL}:{SQL_DIR}/"),
        (RAIZ / "tests" / "analytics" / "indicadores", f"{CONTENEDOR_ETL}:{PRUEBA_DIR}/"),
    ):
        copia = compose.docker("cp", str(origen) + os.sep + ".", destino)
        assert copia.returncode == 0, ((copia.stdout or "") + (copia.stderr or ""))[
            -1500:
        ]

    r = compose.exec_en(
        "etl-worker",
        "python",
        "-",
        input=SCRIPT_IND.read_text(encoding="utf-8"),
        env={
            "HIVE_METASTORE_URI": URI_METASTORE,
            "SQL_DIR": SQL_DIR,
            "PRUEBA_DIR": PRUEBA_DIR,
            "SPARK_DRIVER_MEMORY": "512m",
        },
        timeout=1800,
    )
    texto = (r.stdout or "") + (r.stderr or "")
    fallas = _fallas(texto)
    assert r.returncode == 0 and not fallas, "\n".join(fallas) or texto

    if compose.servicio_arriba("superset") and compose.servicio_arriba(
        "spark-thrift-server"
    ):
        r = subprocess.run(
            [sys.executable, str(SCRIPT_SUP)],
            cwd=str(RAIZ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
        texto = (r.stdout or "") + (r.stderr or "")
        fallas = _fallas(texto)
        assert r.returncode == 0 and not fallas, "\n".join(fallas) or texto
    else:
        pytest.fail(
            "[FALLA] s0. Superset o spark-thrift-server no estan arriba "
            "para verificar visualizaciones"
        )
