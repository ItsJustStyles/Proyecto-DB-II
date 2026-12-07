import os

# Conexión OLTP:
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT")
DB_NAME = os.getenv("DB_NAME")

JDBC_URL = f"jdbc:postgresql://{DB_HOST}:{DB_PORT}/{DB_NAME}"

ETL_DB_USER = "medicitas_etl"
ETL_DB_PASSWORD = os.environ["ETL_DB_PASSWORD"]

# Rutas compartidas (/datos):
DATOS_DIR = os.getenv("DATOS_DIR", "/datos")
CRUDOS_DIR = os.path.join(DATOS_DIR, "crudos")
STAGING_DIR = os.path.join(DATOS_DIR, "staging")
WAREHOUSE_DIR = os.path.join(DATOS_DIR, "warehouse")
CUARENTENA_DIR = os.path.join(DATOS_DIR, "cuarentena")

CHECKPOINT_PATH = os.path.join(DATOS_DIR, "checkpoint", "extraccion.json")
TRANSFORM_CHECKPOINT_PATH = os.path.join(DATOS_DIR, "checkpoint", "transformacion.json")
LOAD_CHECKPOINT_PATH = os.path.join(DATOS_DIR, "checkpoint", "carga.json")
PUBLICACION_ESTADO_PATH = os.path.join(DATOS_DIR, "checkpoint", "estado_publicacion.json")

# Hive Metastore / Spark SQL:
HIVE_METASTORE_URI = os.getenv("HIVE_METASTORE_URI", "")  
DW_DATABASE = os.getenv("DW_DATABASE", "medicitas_dw")

# Ejecucion:
JDBC_JAR = "/opt/jars/postgresql.jar"
SPARK_MASTER = "local[2]"
ZONA_HORARIA = "UTC"
LOCK_TIMEOUT = "30s"
ADVISORY_LOCK_ID = 2026001
FALLAR_ANTES_DE_PUBLICAR = os.getenv("FALLAR_ANTES_DE_PUBLICAR") == "1"
FALLAR_EN_PUBLICACION = os.getenv("FALLAR_EN_PUBLICACION") == "1"  # prueba CA4