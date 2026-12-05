"""Se ejecuta dentro del contenedor etl: python - <crear|verificar|borrar>"""
import os
import sys

from pyspark.sql import SparkSession

# Constantes
BASE_PRUEBA = "prueba_metastore"
WAREHOUSE_DIR = "/datos/warehouse"

modo = sys.argv[1]
spark = (
    SparkSession.builder.master("local[1]")
    .config("hive.metastore.uris", os.environ["HIVE_METASTORE_URI"])
    .config("spark.sql.warehouse.dir", WAREHOUSE_DIR)
    .config("spark.ui.enabled", "false")
    .enableHiveSupport()
    .getOrCreate()
)
try:
    if modo == "crear":
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {BASE_PRUEBA}")
    elif modo == "borrar":
        spark.sql(f"DROP DATABASE IF EXISTS {BASE_PRUEBA} CASCADE")
        print("OK borrar")
        sys.exit(0)
    bases = [r[0] for r in spark.sql("SHOW DATABASES").collect()]
    print("Bases:", bases)
    if BASE_PRUEBA not in bases:
        sys.exit(1)
    print(f"OK {modo}")
finally:
    spark.stop()
