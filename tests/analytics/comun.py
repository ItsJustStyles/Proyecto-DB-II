"""Constantes y helpers compartidos por las pruebas de analitica."""
import re
from pathlib import Path

from tests.utils import compose

DW_DATABASE = "medicitas_dw"
URI_METASTORE = "thrift://hive-metastore:9083"
SCRIPT_METASTORE = (
    Path(__file__).parent / "metastore" / "prueba_metastore_spark.py"
).read_text(encoding="utf-8")


def contar_hechos():
    """Numero de filas de fact_cita via Beeline, o -1 si no se pudo consultar."""
    r = compose.beeline(
        f"SELECT CONCAT('__COUNT__=', COUNT(*)) FROM {DW_DATABASE}.fact_cita;"
    )
    if r["codigo"] != 0:
        return -1
    match = re.search(r"__COUNT__=(\d+)", r["salida"])
    return int(match.group(1)) if match else -1


def spark_metastore(modo, timeout=300):
    """Ejecuta prueba_metastore_spark.py en etl-worker con el modo indicado."""
    r = compose.exec_en(
        "etl-worker",
        "python",
        "-",
        modo,
        input=SCRIPT_METASTORE,
        env={"HIVE_METASTORE_URI": URI_METASTORE},
        timeout=timeout,
    )
    return {"codigo": r.returncode, "salida": (r.stdout or "") + (r.stderr or "")}
