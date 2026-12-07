import argparse
import glob
import json
import os
import shutil
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql.types import IntegerType, LongType, StringType, StructField, StructType, TimestampType

import config

DIMENSIONES_DW = ["dim_clinica", "dim_profesional", "dim_servicio", "dim_fecha"]
# Tablas que se respaldan antes de publicar y se restauran al recuperar.
TABLAS_RESPALDADAS = DIMENSIONES_DW + ["etl_control_cargas"]
# Gate de consultas: los indicadores filtran por esta tabla, asi que mientras la
# publicacion esta en curso o fallida no se sirven resultados parciales (E2-8, CA4).
TABLA_ESTADO = "etl_estado_publicacion"


# ---------- Spark con soporte opcional a Hive Metastore ----------
def crear_spark() -> SparkSession:
    builder = (
        SparkSession.builder.appName("medicitas-carga-dw")
        .master(config.SPARK_MASTER)
        .config("spark.sql.session.timeZone", config.ZONA_HORARIA)
        .config("spark.sql.warehouse.dir", config.WAREHOUSE_DIR)
        .config("spark.ui.enabled", "false")
    )
    if config.HIVE_METASTORE_URI:
        builder = (
            builder.config("hive.metastore.uris", config.HIVE_METASTORE_URI)
            .config("spark.sql.catalogImplementation", "hive")
            .enableHiveSupport()
        )
    return builder.getOrCreate()


# ---------- Control de estado, bloqueo de lectura y checkpoints (E2-8, CA4) ----------
def escribir_json_atomico(ruta: str, contenido: dict) -> None:
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(contenido, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ruta)


def leer_estado_publicacion() -> dict:
    try:
        with open(config.PUBLICACION_ESTADO_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"estado": "DISPONIBLE", "consultas_habilitadas": True}


def actualizar_estado_publicacion(spark: SparkSession, estado: str, habilitadas: bool) -> None:
    """Escribe el gate de consultas (una fila) de forma atomica.

    Los archivos se escriben en un temporal y se renombran sobre `estado.parquet`,
    asi un lector ve siempre la version anterior o la nueva, nunca una mezcla.
    """
    df = spark.createDataFrame(
        [(estado, 1 if habilitadas else 0)],
        "estado string, consultas_habilitadas int",
    )
    ruta = os.path.join(config.WAREHOUSE_DIR, TABLA_ESTADO)
    tmp = ruta + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    df.coalesce(1).write.mode("overwrite").parquet(tmp)
    os.makedirs(ruta, exist_ok=True)
    partes = glob.glob(os.path.join(tmp, "part-*.parquet"))
    if not partes:
        raise RuntimeError("No se pudo escribir el estado de publicacion")
    os.replace(partes[0], os.path.join(ruta, "estado.parquet"))
    shutil.rmtree(tmp, ignore_errors=True)


def verificar_o_recuperar_bloqueo(spark: SparkSession) -> None:
    """
    Si una ejecución previa falló durante la publicación, restaura el backup antes de continuar
    o mantiene las consultas bloqueadas hasta recuperar un estado íntegro (E2-8, CA4).
    """
    estado = leer_estado_publicacion()
    if estado.get("estado") in ("PUBLICANDO", "FALLIDO_BLOQUEADO"):
        actualizar_estado_publicacion(spark, "PUBLICANDO", False)
        backup_dir = estado.get("backup_dir")
        if backup_dir and os.path.exists(backup_dir):
            print(f"Recuperando publicación interrumpida del lote {estado.get('lote_id')}...")
            restaurar_desde_backup(backup_dir, estado.get("particiones_pendientes", []))
            shutil.rmtree(backup_dir, ignore_errors=True)
            escribir_json_atomico(
                config.PUBLICACION_ESTADO_PATH,
                {
                    "estado": "RECUPERADO_Y_DISPONIBLE",
                    "consultas_habilitadas": True,
                    "recuperado_en": datetime.now(timezone.utc).isoformat(),
                },
            )
            actualizar_estado_publicacion(spark, "DISPONIBLE", True)
        else:
            raise RuntimeError(
                "El warehouse está bloqueado por una publicación fallida sin respaldo automático. "
                "Consultas analíticas deshabilitadas hasta recuperar."
            )
    else:
        actualizar_estado_publicacion(
            spark,
            estado.get("estado", "DISPONIBLE"),
            bool(estado.get("consultas_habilitadas", True)),
        )


def leer_ultimo_lote_cargado() -> str | None:
    try:
        with open(config.LOAD_CHECKPOINT_PATH, encoding="utf-8") as f:
            return json.load(f).get("ultimo_lote_id")
    except FileNotFoundError:
        return None


def obtener_lotes_listos_para_cargar(lote_especifico: str | None = None) -> list[str]:
    if lote_especifico:
        ruta_man = os.path.join(config.STAGING_DIR, lote_especifico, "manifiesto_transform.json")
        if not os.path.exists(ruta_man):
            raise FileNotFoundError(f"No existe staging preparado para el lote {lote_especifico}")
        return [lote_especifico]

    ultimo = leer_ultimo_lote_cargado()
    pendientes = []
    for ruta in sorted(glob.glob(os.path.join(config.STAGING_DIR, "lote_*"))):
        if ruta.endswith(".tmp") or not os.path.isdir(ruta):
            continue
        ruta_man = os.path.join(ruta, "manifiesto_transform.json")
        if not os.path.exists(ruta_man):
            continue
        with open(ruta_man, encoding="utf-8") as f:
            if json.load(f).get("estado") != "LISTO_PARA_PUBLICAR":
                continue
        lote_id = os.path.basename(ruta)
        if ultimo is None or lote_id > ultimo:
            pendientes.append(lote_id)
    return pendientes


# ---------- Respaldo y sustitución atómica por partición ----------
def crear_respaldo_previo(lote_id: str, particiones_afectadas: list[str]) -> str:
    backup_dir = os.path.join(config.WAREHOUSE_DIR, f".backup_{lote_id}")
    if os.path.exists(backup_dir):
        shutil.rmtree(backup_dir)
    os.makedirs(backup_dir, exist_ok=True)

    for dim in TABLAS_RESPALDADAS:
        origen_dim = os.path.join(config.WAREHOUSE_DIR, dim)
        if os.path.exists(origen_dim):
            shutil.copytree(origen_dim, os.path.join(backup_dir, dim))

    for part in particiones_afectadas:
        origen_part = os.path.join(config.WAREHOUSE_DIR, "fact_cita", f"anio_mes={part}")
        if os.path.exists(origen_part):
            shutil.copytree(origen_part, os.path.join(backup_dir, "fact_cita", f"anio_mes={part}"))

    return backup_dir


def restaurar_desde_backup(backup_dir: str, particiones_afectadas: list[str]) -> None:
    for dim in TABLAS_RESPALDADAS:
        respaldo_dim = os.path.join(backup_dir, dim)
        destino_dim = os.path.join(config.WAREHOUSE_DIR, dim)
        if os.path.exists(respaldo_dim):
            if os.path.exists(destino_dim):
                shutil.rmtree(destino_dim)
            shutil.copytree(respaldo_dim, destino_dim)

    for part in particiones_afectadas:
        respaldo_part = os.path.join(backup_dir, "fact_cita", f"anio_mes={part}")
        destino_part = os.path.join(config.WAREHOUSE_DIR, "fact_cita", f"anio_mes={part}")
        if os.path.exists(destino_part):
            shutil.rmtree(destino_part)
        if os.path.exists(respaldo_part):
            shutil.copytree(respaldo_part, destino_part)


def sustituir_archivos_warehouse(
    ruta_staging: str, particiones_afectadas: list[str], estado_publicacion: dict
) -> None:
    os.makedirs(config.WAREHOUSE_DIR, exist_ok=True)

    # 1. Publicar dimensiones (reconstrucción completa con claves estables)
    for dim in DIMENSIONES_DW:
        src = os.path.join(ruta_staging, dim)
        dst = os.path.join(config.WAREHOUSE_DIR, dim)
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

    # 2. Publicar únicamente las particiones afectadas de fact_cita
    fact_dir = os.path.join(config.WAREHOUSE_DIR, "fact_cita")
    os.makedirs(fact_dir, exist_ok=True)

    pendientes = list(particiones_afectadas)
    completadas = []

    for idx, part in enumerate(particiones_afectadas):
        if config.FALLAR_EN_PUBLICACION and idx == len(particiones_afectadas) - 1:
            raise RuntimeError(f"Falla simulada al publicar partición anio_mes={part}")

        src_part = os.path.join(ruta_staging, "fact_cita", f"anio_mes={part}")
        dst_part = os.path.join(fact_dir, f"anio_mes={part}")

        if os.path.exists(dst_part):
            shutil.rmtree(dst_part)
        if os.path.exists(src_part):
            shutil.copytree(src_part, dst_part)

        pendientes.remove(part)
        completadas.append(part)
        estado_publicacion["particiones_pendientes"] = pendientes
        estado_publicacion["particiones_completadas"] = completadas
        escribir_json_atomico(config.PUBLICACION_ESTADO_PATH, estado_publicacion)


def registrar_metadata_actualizacion(spark: SparkSession, lote_id: str, manifiesto: dict) -> str:
    """Persiste la marca de última carga completada para mostrar en el dashboard (E2-9)."""
    ahora_utc = datetime.now(timezone.utc)
    esquema = StructType([
        StructField("lote_id", StringType()),
        StructField("actualizado_en_utc", TimestampType()),
        StructField("citas_leidas", LongType()),
        StructField("citas_validas", LongType()),
        StructField("citas_cuarentena", LongType()),
        StructField("particiones_actualizadas", IntegerType()),
    ])
    fila = [(
        lote_id,
        ahora_utc,
        int(manifiesto.get("leidas", 0)),
        int(manifiesto.get("validas_unicas", 0)),
        int(manifiesto.get("rechazadas_cuarentena", 0)),
        len(manifiesto.get("particiones_afectadas", [])),
    )]
    df_meta = spark.createDataFrame(fila, schema=esquema)
    ruta_meta = os.path.join(config.WAREHOUSE_DIR, "etl_control_cargas")
    df_meta.write.mode("append").parquet(ruta_meta)
    return ahora_utc.isoformat()


# ---------- Registro en Hive Metastore / Spark SQL (E2-7) ----------
def catalogar_en_hive_metastore(spark: SparkSession) -> None:
    if not config.HIVE_METASTORE_URI:
        print("HIVE_METASTORE_URI no configurada; tablas Parquet publicadas en disco.")
        return

    db = config.DW_DATABASE
    wh = config.WAREHOUSE_DIR

    spark.sql(f"CREATE DATABASE IF NOT EXISTS {db} LOCATION '{wh}'")
    spark.sql(f"USE {db}")

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.dim_clinica (
            clinica_id BIGINT,
            nombre STRING,
            zona_horaria STRING,
            activa BOOLEAN,
            clinica_sk BIGINT
        )
        STORED AS PARQUET
        LOCATION '{wh}/dim_clinica'
    """)

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.dim_profesional (
            clinica_id BIGINT,
            profesional_id BIGINT,
            nombre_profesional STRING,
            especialidad_id INT,
            especialidad STRING,
            activo BOOLEAN,
            profesional_sk BIGINT
        )
        STORED AS PARQUET
        LOCATION '{wh}/dim_profesional'
    """)

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.dim_servicio (
            clinica_id BIGINT,
            servicio_id BIGINT,
            nombre_servicio STRING,
            especialidad_id INT,
            especialidad STRING,
            duracion_min INT,
            activo BOOLEAN,
            servicio_sk BIGINT
        )
        STORED AS PARQUET
        LOCATION '{wh}/dim_servicio'
    """)

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.dim_fecha (
            fecha_sk INT,
            fecha DATE,
            anio INT,
            trimestre INT,
            mes INT,
            anio_mes STRING,
            dia INT,
            dia_semana INT,
            es_fin_de_semana BOOLEAN
        )
        STORED AS PARQUET
        LOCATION '{wh}/dim_fecha'
    """)

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.fact_cita (
            cita_id BIGINT,
            clinica_id BIGINT,
            clinica_sk BIGINT,
            profesional_sk BIGINT,
            servicio_sk BIGINT,
            estado_id INT,
            estado_codigo STRING,
            cita_origen_id BIGINT,
            inicio_utc TIMESTAMP,
            fin_utc TIMESTAMP,
            creada_en_utc TIMESTAMP,
            actualizada_en_utc TIMESTAMP,
            fecha_inicio_local DATE,
            fecha_creacion_local DATE,
            fecha_inicio_sk INT,
            fecha_creacion_sk INT,
            duracion_min INT,
            anticipacion_horas DOUBLE,
            es_atendida INT,
            es_ausente INT,
            es_cancelada INT,
            es_reprogramada INT,
            version INT,
            cambio_seq BIGINT,
            lote_id STRING,
            procesado_en TIMESTAMP
        )
        PARTITIONED BY (anio_mes STRING)
        STORED AS PARQUET
        LOCATION '{wh}/fact_cita'
    """)
    spark.sql(f"MSCK REPAIR TABLE {db}.fact_cita")

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.etl_control_cargas (
            lote_id STRING,
            actualizado_en_utc TIMESTAMP,
            citas_leidas BIGINT,
            citas_validas BIGINT,
            citas_cuarentena BIGINT,
            particiones_actualizadas INT
        )
        STORED AS PARQUET
        LOCATION '{wh}/etl_control_cargas'
    """)

    spark.sql(f"""
        CREATE EXTERNAL TABLE IF NOT EXISTS {db}.{TABLA_ESTADO} (
            estado STRING,
            consultas_habilitadas INT
        )
        STORED AS PARQUET
        LOCATION '{wh}/{TABLA_ESTADO}'
    """)


# ---------- Proceso principal ----------
def publicar_lote(spark: SparkSession, lote_id: str) -> None:
    ruta_staging = os.path.join(config.STAGING_DIR, lote_id)
    with open(os.path.join(ruta_staging, "manifiesto_transform.json"), encoding="utf-8") as f:
        manifiesto = json.load(f)

    particiones = manifiesto.get("particiones_afectadas", [])
    backup_dir = crear_respaldo_previo(lote_id, particiones)

    estado_pub = {
        "estado": "PUBLICANDO",
        "consultas_habilitadas": False,
        "lote_id": lote_id,
        "backup_dir": backup_dir,
        "particiones_pendientes": list(particiones),
        "particiones_completadas": [],
        "iniciado_en": datetime.now(timezone.utc).isoformat(),
    }
    # Bloquea consultas analíticas durante la sustitución física (E2-8, CA4)
    escribir_json_atomico(config.PUBLICACION_ESTADO_PATH, estado_pub)
    actualizar_estado_publicacion(spark, "PUBLICANDO", False)

    try:
        sustituir_archivos_warehouse(ruta_staging, particiones, estado_pub)
        actualizado_en = registrar_metadata_actualizacion(spark, lote_id, manifiesto)
        catalogar_en_hive_metastore(spark)

        shutil.rmtree(backup_dir, ignore_errors=True)
        escribir_json_atomico(
            config.PUBLICACION_ESTADO_PATH,
            {
                "estado": "DISPONIBLE",
                "consultas_habilitadas": True,
                "ultimo_lote_id": lote_id,
                "actualizado_en_utc": actualizado_en,
                "particiones_completadas": particiones,
            },
        )
        actualizar_estado_publicacion(spark, "DISPONIBLE", True)
        escribir_json_atomico(
            config.LOAD_CHECKPOINT_PATH,
            {
                "ultimo_lote_id": lote_id,
                "actualizado_en_utc": actualizado_en,
                "particiones": particiones,
            },
        )
        print(f"OK load {lote_id}: particiones={particiones}, actualizado_en={actualizado_en}")
    except Exception:
        # Las consultas siguen bloqueadas (consultas_habilitadas=False) hasta recuperar (CA4)
        estado_pub["estado"] = "FALLIDO_BLOQUEADO"
        escribir_json_atomico(config.PUBLICACION_ESTADO_PATH, estado_pub)
        actualizar_estado_publicacion(spark, "FALLIDO_BLOQUEADO", False)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga y publicación al Data Warehouse MediCitas")
    parser.add_argument("--lote-id", default=None, help="Publicar un lote específico (opcional)")
    args = parser.parse_args()

    spark = crear_spark()
    try:
        # El gate existe desde el arranque: las consultas se habilitan solo cuando
        # el warehouse esta en un estado integro (E2-8, CA4).
        verificar_o_recuperar_bloqueo(spark)
        catalogar_en_hive_metastore(spark)

        lotes = obtener_lotes_listos_para_cargar(args.lote_id)
        if not lotes:
            print("No hay lotes nuevos listos en staging para publicar.")
            return
        for lote_id in lotes:
            publicar_lote(spark, lote_id)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()