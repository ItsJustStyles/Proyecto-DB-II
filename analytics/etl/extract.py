import argparse
import glob
import json
import os
import shutil
from datetime import datetime, timezone

import psycopg2
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, max as max_
from pyspark.sql.types import (BooleanType, IntegerType, LongType, StringType,
                               StructField, StructType, TimestampType)

import config

FORMATO_FECHA = "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX"  # conserva microsegundos


# ---------- Esquemas ----------
ESQUEMA_CITA = StructType([
    StructField("cita_id", LongType()),
    StructField("clinica_id", LongType()),
    StructField("profesional_id", LongType()),
    StructField("servicio_id", LongType()),
    StructField("estado_id", IntegerType()),
    StructField("cita_origen_id", LongType()),
    StructField("inicio", TimestampType()),
    StructField("fin", TimestampType()),
    StructField("creada_en", TimestampType()),
    StructField("actualizada_en", TimestampType()),
    StructField("version", IntegerType()),
    StructField("cambio_seq", LongType()),
])


def _esquema(*campos):
    return StructType([StructField(nombre, tipo) for nombre, tipo in campos])


DIMENSIONES = {
    "clinica": _esquema(
        ("clinica_id", LongType()), ("nombre", StringType()),
        ("zona_horaria", StringType()), ("activa", BooleanType())),
    "profesional": _esquema(
        ("profesional_id", LongType()), ("clinica_id", LongType()),
        ("especialidad_id", IntegerType()), ("nombre", StringType()),
        ("activo", BooleanType())),
    "servicio": _esquema(
        ("servicio_id", LongType()), ("clinica_id", LongType()),
        ("especialidad_id", IntegerType()), ("nombre", StringType()),
        ("duracion_min", IntegerType()), ("activo", BooleanType())),
    "especialidad": _esquema(
        ("especialidad_id", IntegerType()), ("nombre", StringType())),
    "estado_cita": _esquema(
        ("estado_id", IntegerType()), ("codigo", StringType())),
}


# ---------- Punto de control y manifiesto ----------
def leer_checkpoint() -> int:
    try:
        with open(config.CHECKPOINT_PATH, encoding="utf-8") as f:
            return json.load(f)["cambio_seq"]
    except FileNotFoundError:
        return 0


def guardar_checkpoint(cambio_seq: int, lote_id: str) -> None:
    os.makedirs(os.path.dirname(config.CHECKPOINT_PATH), exist_ok=True)
    tmp = config.CHECKPOINT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"cambio_seq": cambio_seq, "lote_id": lote_id}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, config.CHECKPOINT_PATH)


def escribir_manifiesto(carpeta: str, datos: dict) -> None:
    ruta = os.path.join(carpeta, "manifiesto.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({**datos, "estado": "COMPLETO"}, f, indent=2)
        f.flush()
        os.fsync(f.fileno())


# ---------- Conexiones y lectura ----------
def crear_spark() -> SparkSession:
    return (
        SparkSession.builder.appName("medicitas-extraccion")
        .master(config.SPARK_MASTER)
        .config("spark.jars", config.JDBC_JAR)
        .config("spark.driver.extraClassPath", config.JDBC_JAR)
        .config("spark.sql.session.timeZone", config.ZONA_HORARIA)
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )


def conectar():
    return psycopg2.connect(
        host=config.DB_HOST, port=config.DB_PORT, dbname=config.DB_NAME,
        user=config.ETL_DB_USER, password=config.ETL_DB_PASSWORD)


def extraer_tabla(spark: SparkSession, consulta: str, esquema: StructType, destino: str) -> int:
    df = (
        spark.read.format("jdbc")
        .option("url", config.JDBC_URL)
        .option("driver", "org.postgresql.Driver")
        .option("user", config.ETL_DB_USER)
        .option("password", config.ETL_DB_PASSWORD)
        .option("query", consulta)
        .load()
        .select([col(c.name).cast(c.dataType).alias(c.name) for c in esquema])
    )
    df.write.mode("errorifexists").option("timestampFormat", FORMATO_FECHA).json(destino)
    return spark.read.schema(esquema).option("timestampFormat", FORMATO_FECHA).json(destino).count()


def extraer_dimensiones(spark, carpeta: str) -> dict:
    cantidades = {}
    for tabla, esquema in DIMENSIONES.items():
        consulta = f"SELECT {', '.join(esquema.fieldNames())} FROM {tabla}"
        cantidades[tabla] = extraer_tabla(spark, consulta, esquema, os.path.join(carpeta, tabla))
    return cantidades


def _validar_iso(valor: str | None) -> str | None:
    if not valor or not valor.strip():
        return None
    limpio = valor.strip()
    datetime.fromisoformat(limpio.replace("Z", "+00:00"))
    return limpio


# ---------- Proceso principal ----------
def main() -> None:
    parser = argparse.ArgumentParser(description="Extracción OLTP MediCitas")
    parser.add_argument("--lote-id", default=None, help="Identificador de lote específico (opcional)")
    parser.add_argument("--fecha-inicio", default=None, help="Inicio de período ISO-8601 (opcional)")
    parser.add_argument("--fecha-fin", default=None, help="Fin de período ISO-8601 (opcional)")
    args = parser.parse_args()

    fecha_inicio = _validar_iso(args.fecha_inicio)
    fecha_fin = _validar_iso(args.fecha_fin)
    es_extraccion_por_periodo = bool(fecha_inicio or fecha_fin)

    spark = crear_spark()
    control = conectar()
    try:
        with control.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (config.ADVISORY_LOCK_ID,))
            if not cur.fetchone()[0]:
                raise RuntimeError("Ya hay una extracción en curso")

            for resto in glob.glob(os.path.join(config.CRUDOS_DIR, "*.tmp")):
                shutil.rmtree(resto)

            desde = 0 if es_extraccion_por_periodo else leer_checkpoint()
            lote_id = (
                args.lote_id.strip()
                if args.lote_id and args.lote_id.strip()
                else "lote_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            )
            final = os.path.join(config.CRUDOS_DIR, lote_id)
            if os.path.exists(final):
                raise FileExistsError(f"El lote {lote_id} ya existe en {config.CRUDOS_DIR}")
            tmp = final + ".tmp"
            os.makedirs(tmp)

            condiciones_sql = ["cambio_seq > %s"]
            params_sql: list = [desde]
            condiciones_spark = [f"cambio_seq > {int(desde)}"]

            if fecha_inicio:
                condiciones_sql.append("inicio >= %s::timestamptz")
                params_sql.append(fecha_inicio)
                condiciones_spark.append(f"inicio >= TIMESTAMPTZ '{fecha_inicio}'")
            if fecha_fin:
                condiciones_sql.append("inicio <= %s::timestamptz")
                params_sql.append(fecha_fin)
                condiciones_spark.append(f"inicio <= TIMESTAMPTZ '{fecha_fin}'")

            where_sql = " AND ".join(condiciones_sql)
            where_spark = " AND ".join(condiciones_spark)

            cur.execute("SELECT set_config('lock_timeout', %s, true)", (config.LOCK_TIMEOUT,))
            cur.execute("SELECT fn_etl_bloquear_origen()")
            cur.execute(f"SELECT count(*) FROM cita WHERE {where_sql}", tuple(params_sql))
            esperadas = cur.fetchone()[0]

            ruta_citas = os.path.join(tmp, "cita")
            consulta = f"SELECT {', '.join(ESQUEMA_CITA.fieldNames())} FROM cita WHERE {where_spark}"
            leidas = extraer_tabla(spark, consulta, ESQUEMA_CITA, ruta_citas)
            if leidas != esperadas:
                raise RuntimeError(f"Lote incompleto: {leidas} de {esperadas} citas")
            dimensiones = extraer_dimensiones(spark, tmp)
            control.commit()

            maximo = spark.read.schema(ESQUEMA_CITA).json(ruta_citas).agg(max_("cambio_seq")).first()[0]
            hasta = maximo if maximo is not None else desde
            escribir_manifiesto(tmp, {
                "lote_id": lote_id,
                "ventana": {
                    "desde_exclusivo": desde,
                    "hasta_inclusivo": hasta,
                    "fecha_inicio": fecha_inicio,
                    "fecha_fin": fecha_fin,
                },
                "cantidades": {"cita": leidas, **dimensiones},
                "esquemas": {
                    "cita": ESQUEMA_CITA.jsonValue(),
                    **{t: e.jsonValue() for t, e in DIMENSIONES.items()},
                },
            })

            if config.FALLAR_ANTES_DE_PUBLICAR:
                raise RuntimeError("Falla simulada antes de publicar el lote")

            os.rename(tmp, final)
            if not es_extraccion_por_periodo:
                guardar_checkpoint(hasta, lote_id)
            print(f"OK {lote_id}: {leidas} citas, checkpoint {desde} -> {hasta}")
    finally:
        control.close()
        spark.stop()


if __name__ == "__main__":
    main()