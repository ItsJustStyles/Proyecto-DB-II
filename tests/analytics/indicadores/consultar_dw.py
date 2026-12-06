"""Ejecuta un indicador contra el warehouse REAL (medicitas_dw). Dentro de etl-worker:
    python - <archivo.sql>   (ej. c_tasa_cancelacion.sql)   con SQL_DIR montado en /sql
"""
import os
import sys

from pyspark.sql import SparkSession

archivo = sys.argv[1]
spark = (SparkSession.builder.master("local[1]")
         .config("hive.metastore.uris", os.environ["HIVE_METASTORE_URI"])
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.enabled", "false")
         .enableHiveSupport().getOrCreate())
try:
    spark.sql("USE medicitas_dw")
    texto = open(os.path.join(os.getenv("SQL_DIR", "/sql"), "indicadores", archivo),
                 encoding="utf-8").read().strip().rstrip(";")
    spark.sql(texto).orderBy("clinica_id", "anio_mes").show(200, truncate=False)
finally:
    spark.stop()