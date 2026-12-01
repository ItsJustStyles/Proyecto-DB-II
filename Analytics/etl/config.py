import os

# Conexión:
DB_HOST = os.getenv("DB_HOST")
DB_PORT = os.getenv("DB_PORT")
DB_NAME = os.getenv("DB_NAME")

JDBC_URL = f"jdbc:postgresql://{DB_HOST}:{DB_PORT}/{DB_NAME}"

ETL_DB_USER = "medicitas_etl"
ETL_DB_PASSWORD = os.environ["ETL_DB_PASSWORD"]

# Rutas:
DATOS_DIR = os.getenv("DATOS_DIR", "/datos")
CRUDOS_DIR = os.path.join(DATOS_DIR, "crudos")
CHECKPOINT_PATH = os.path.join(DATOS_DIR, "checkpoint", "extraccion.json")

# Ejecucion:
JDBC_JAR = "/opt/jars/postgresql.jar"
SPARK_MASTER = "local[2]"
ZONA_HORARIA = "UTC"
LOCK_TIMEOUT = "30s"
ADVISORY_LOCK_ID = 2026001  # evita dos extracciones a la vez
FALLAR_ANTES_DE_PUBLICAR = os.getenv("FALLAR_ANTES_DE_PUBLICAR") == "1"  # solo pruebas