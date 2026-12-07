"""Pipeline completo dentro de etl-worker (CA2, CA3, CA4, CA5).

Equivalente a test_pipeline.ps1: copia el SQL al contenedor ya levantado y
ejecuta verificar_pipeline_completo.py por stdin (sin crear otro contenedor).
"""
import os
from pathlib import Path

import pytest

from tests.analytics.comun import URI_METASTORE
from tests.utils import compose

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "tests" / "analytics" / "pipeline" / "verificar_pipeline_completo.py"
DESTINO_SQL = "/tmp/sql_ca2"
CONTENEDOR_ETL = "medicitas_etl_runner"

pytestmark = [pytest.mark.analytics, pytest.mark.destructivo, pytest.mark.lento]


def _salida(r):
    return (r.stdout or "") + (r.stderr or "")


def test_pipeline_completo():
    compose.requiere_servicios("etl-worker", "app")
    compose.exec_en("etl-worker", "mkdir", "-p", DESTINO_SQL)
    copia = compose.docker(
        "cp",
        str(RAIZ / "analytics" / "sql") + os.sep + ".",
        f"{CONTENEDOR_ETL}:{DESTINO_SQL}/",
    )
    assert copia.returncode == 0, _salida(copia)[-1500:]

    r = compose.exec_en(
        "etl-worker",
        "python",
        "-",
        input=SCRIPT.read_text(encoding="utf-8"),
        env={"HIVE_METASTORE_URI": URI_METASTORE, "SQL_DIR": DESTINO_SQL},
        timeout=1800,
    )
    texto = _salida(r)
    fallas = [l for l in texto.splitlines() if l.startswith("[FALLA]")]
    assert r.returncode == 0 and not fallas, "\n".join(fallas) or texto
