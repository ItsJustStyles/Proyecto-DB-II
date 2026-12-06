import argparse
import glob
import json
import os
import shutil
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql.functions import (
    coalesce,
    col,
    concat_ws,
    current_timestamp,
    date_format,
    dayofmonth,
    dayofweek,
    desc,
    from_utc_timestamp,
    lit,
    max as max_,
    month,
    quarter,
    row_number,
    to_date,
    unix_timestamp,
    when,
    year,
)
from pyspark.sql.types import IntegerType, LongType, StructField, StructType

import config
from extract import DIMENSIONES, ESQUEMA_CITA, FORMATO_FECHA

ESTADOS_VALIDOS = {
    1: "RESERVADA",
    2: "ATENDIDA",
    3: "AUSENTE",
    4: "CANCELADA",
    5: "REPROGRAMADA",
}


# ---------- Spark y Checkpoints ----------
def crear_spark() -> SparkSession:
    return (
        SparkSession.builder.appName("medicitas-transformacion")
        .master(config.SPARK_MASTER)
        .config("spark.sql.session.timeZone", config.ZONA_HORARIA)
        .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )


def leer_ultimo_lote_transformado() -> str | None:
    try:
        with open(config.TRANSFORM_CHECKPOINT_PATH, encoding="utf-8") as f:
            return json.load(f).get("ultimo_lote_id")
    except FileNotFoundError:
        return None


def guardar_checkpoint_transform(lote_id: str, resumen: dict) -> None:
    os.makedirs(os.path.dirname(config.TRANSFORM_CHECKPOINT_PATH), exist_ok=True)
    tmp = config.TRANSFORM_CHECKPOINT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(
            {
                "ultimo_lote_id": lote_id,
                "procesado_en": datetime.now(timezone.utc).isoformat(),
                **resumen,
            },
            f,
            indent=2,
        )
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, config.TRANSFORM_CHECKPOINT_PATH)


def obtener_lotes_pendientes(lote_especifico: str | None = None) -> list[str]:
    """Devuelve los lote_id completos en CRUDOS_DIR pendientes de transformar."""
    if lote_especifico:
        ruta_manifiesto = os.path.join(config.CRUDOS_DIR, lote_especifico, "manifiesto.json")
        if not os.path.exists(ruta_manifiesto):
            raise FileNotFoundError(f"No existe manifiesto completo para el lote {lote_especifico}")
        with open(ruta_manifiesto, encoding="utf-8") as f:
            if json.load(f).get("estado") != "COMPLETO":
                raise RuntimeError(f"El lote {lote_especifico} no está marcado como COMPLETO")
        return [lote_especifico]

    ultimo = leer_ultimo_lote_transformado()
    candidatos = []
    for ruta in sorted(glob.glob(os.path.join(config.CRUDOS_DIR, "lote_*"))):
        if ruta.endswith(".tmp") or not os.path.isdir(ruta):
            continue
        manifiesto = os.path.join(ruta, "manifiesto.json")
        if not os.path.exists(manifiesto):
            continue
        with open(manifiesto, encoding="utf-8") as f:
            if json.load(f).get("estado") != "COMPLETO":
                continue
        lote_id = os.path.basename(ruta)
        if ultimo is None or lote_id > ultimo:
            candidatos.append(lote_id)
    return candidatos


def _tiene_parquet(ruta: str) -> bool:
    """True solo si la carpeta contiene datos Parquet.

    Una tabla recien catalogada en Hive (warehouse_init) crea la carpeta vacia;
    leerla con spark.read.parquet falla por no poder inferir el esquema.
    """
    return os.path.isdir(ruta) and bool(
        glob.glob(os.path.join(ruta, "**", "*.parquet"), recursive=True)
    )


# ---------- Dimensiones (SCD Tipo 1 con claves sustitutas estables) ----------
def _asignar_sk_estable(
    spark: SparkSession,
    df_nuevo: DataFrame,
    ruta_wh: str,
    col_sk: str,
    claves_negocio: list[str],
) -> DataFrame:
    """Conserva *_sk existentes en warehouse y genera nuevas claves secuenciales para altas."""
    if _tiene_parquet(ruta_wh):
        df_prev = spark.read.parquet(ruta_wh).select(*claves_negocio, col_sk)
        max_sk = df_prev.agg(max_(col(col_sk))).first()[0] or 0
        df_joined = df_nuevo.join(df_prev, on=claves_negocio, how="left")
    else:
        max_sk = 0
        df_joined = df_nuevo.withColumn(col_sk, lit(None).cast(LongType()))

    df_con_sk = df_joined.filter(col(col_sk).isNotNull())
    df_sin_sk = df_joined.filter(col(col_sk).isNull()).drop(col_sk).orderBy(*claves_negocio)

    esquema_salida = StructType([*df_sin_sk.schema.fields, StructField(col_sk, LongType())])
    rdd_indexado = df_sin_sk.rdd.zipWithIndex().map(
        lambda par: (*par[0], int(par[1]) + 1 + int(max_sk))
    )
    df_nuevas_sk = spark.createDataFrame(rdd_indexado, schema=esquema_salida)
    return df_con_sk.unionByName(df_nuevas_sk)


def construir_dimensiones(spark: SparkSession, carpeta_crudos: str) -> dict[str, DataFrame]:
    dims_crudo = {
        nombre: spark.read.schema(esquema)
        .option("timestampFormat", FORMATO_FECHA)
        .json(os.path.join(carpeta_crudos, nombre))
        for nombre, esquema in DIMENSIONES.items()
    }

    # 1. dim_clinica
    df_clinica = _asignar_sk_estable(
        spark,
        dims_crudo["clinica"].dropDuplicates(["clinica_id"]),
        os.path.join(config.WAREHOUSE_DIR, "dim_clinica"),
        "clinica_sk",
        ["clinica_id"],
    )

    # 2. dim_profesional (enriquecida con nombre de especialidad, SCD Tipo 1)
    prof_base = (
        dims_crudo["profesional"]
        .dropDuplicates(["clinica_id", "profesional_id"])
        .alias("p")
        .join(
            dims_crudo["especialidad"].dropDuplicates(["especialidad_id"]).alias("e"),
            col("p.especialidad_id") == col("e.especialidad_id"),
            "left",
        )
        .select(
            col("p.clinica_id"),
            col("p.profesional_id"),
            col("p.nombre").alias("nombre_profesional"),
            col("p.especialidad_id"),
            coalesce(col("e.nombre"), lit("SIN_ESPECIALIDAD")).alias("especialidad"),
            col("p.activo"),
        )
    )
    df_profesional = _asignar_sk_estable(
        spark,
        prof_base,
        os.path.join(config.WAREHOUSE_DIR, "dim_profesional"),
        "profesional_sk",
        ["clinica_id", "profesional_id"],
    )

    # 3. dim_servicio (enriquecida con nombre de especialidad, SCD Tipo 1)
    serv_base = (
        dims_crudo["servicio"]
        .dropDuplicates(["clinica_id", "servicio_id"])
        .alias("s")
        .join(
            dims_crudo["especialidad"].dropDuplicates(["especialidad_id"]).alias("e"),
            col("s.especialidad_id") == col("e.especialidad_id"),
            "left",
        )
        .select(
            col("s.clinica_id"),
            col("s.servicio_id"),
            col("s.nombre").alias("nombre_servicio"),
            col("s.especialidad_id"),
            coalesce(col("e.nombre"), lit("SIN_ESPECIALIDAD")).alias("especialidad"),
            col("s.duracion_min"),
            col("s.activo"),
        )
    )
    df_servicio = _asignar_sk_estable(
        spark,
        serv_base,
        os.path.join(config.WAREHOUSE_DIR, "dim_servicio"),
        "servicio_sk",
        ["clinica_id", "servicio_id"],
    )

    return {
        "dim_clinica": df_clinica,
        "dim_profesional": df_profesional,
        "dim_servicio": df_servicio,
    }


def construir_dim_fecha(spark: SparkSession, df_hechos: DataFrame) -> DataFrame:
    """Construye/actualiza dim_fecha a partir de las fechas locales de creación y atención."""
    fechas_inicio = df_hechos.select(col("fecha_inicio_local").alias("fecha"))
    fechas_creacion = df_hechos.select(col("fecha_creacion_local").alias("fecha"))
    nuevas = fechas_inicio.union(fechas_creacion).filter(col("fecha").isNotNull()).distinct()

    ruta_wh = os.path.join(config.WAREHOUSE_DIR, "dim_fecha")
    if _tiene_parquet(ruta_wh):
        previas = spark.read.parquet(ruta_wh).select(col("fecha"))
        todas = nuevas.union(previas).distinct()
    else:
        todas = nuevas

    return todas.select(
        date_format(col("fecha"), "yyyyMMdd").cast(IntegerType()).alias("fecha_sk"),
        col("fecha"),
        year(col("fecha")).alias("anio"),
        quarter(col("fecha")).alias("trimestre"),
        month(col("fecha")).alias("mes"),
        date_format(col("fecha"), "yyyy-MM").alias("anio_mes"),
        dayofmonth(col("fecha")).alias("dia"),
        dayofweek(col("fecha")).alias("dia_semana"),
        when(dayofweek(col("fecha")).isin(1, 7), lit(True)).otherwise(lit(False)).alias("es_fin_de_semana"),
    )


# ---------- Validación, Cuarentena y Transformación de Hechos ----------
def validar_y_separar_cuarentena(
    df_citas: DataFrame,
    dim_clinica: DataFrame,
    dim_profesional: DataFrame,
    dim_servicio: DataFrame,
) -> tuple[DataFrame, DataFrame]:
    """Valida reglas de calidad y referencias dimensionales. Devuelve (validas, rechazadas)."""
    c = df_citas.alias("c")
    cl = dim_clinica.select("clinica_id", "clinica_sk", "zona_horaria").alias("cl")
    pr = dim_profesional.select("clinica_id", "profesional_id", "profesional_sk").alias("pr")
    sv = dim_servicio.select("clinica_id", "servicio_id", "servicio_sk", "duracion_min").alias("sv")

    evaluado = (
        c.join(cl, col("c.clinica_id") == col("cl.clinica_id"), "left")
        .join(
            pr,
            (col("c.clinica_id") == col("pr.clinica_id"))
            & (col("c.profesional_id") == col("pr.profesional_id")),
            "left",
        )
        .join(
            sv,
            (col("c.clinica_id") == col("sv.clinica_id"))
            & (col("c.servicio_id") == col("sv.servicio_id")),
            "left",
        )
    )

    motivos = concat_ws(
        "; ",
        when(col("c.cita_id").isNull(), lit("cita_id nulo")),
        when(col("c.clinica_id").isNull(), lit("clinica_id nulo")),
        when(col("c.profesional_id").isNull(), lit("profesional_id nulo")),
        when(col("c.servicio_id").isNull(), lit("servicio_id nulo")),
        when(col("c.estado_id").isNull(), lit("estado_id nulo")),
        when(~col("c.estado_id").isin(list(ESTADOS_VALIDOS.keys())), lit("estado_id fuera de catalogo")),
        when(col("c.inicio").isNull() | col("c.fin").isNull() | col("c.creada_en").isNull(), lit("marca temporal nula")),
        when(col("c.fin") <= col("c.inicio"), lit("fin menor o igual a inicio")),
        when(col("c.version").isNull() | (col("c.version") < 1), lit("version invalida")),
        when(col("cl.clinica_sk").isNull(), lit("clinica_id inexistente en dim_clinica")),
        when(col("pr.profesional_sk").isNull(), lit("profesional_id inexistente en clinica")),
        when(col("sv.servicio_sk").isNull(), lit("servicio_id inexistente en clinica")),
    )

    con_motivo = evaluado.withColumn("motivo_rechazo", motivos)

    rechazadas = (
        con_motivo.filter(col("motivo_rechazo") != "")
        .select("c.*", col("motivo_rechazo"), current_timestamp().alias("rechazado_en"))
    )

    validas = con_motivo.filter(col("motivo_rechazo") == "").select(
        col("c.cita_id"),
        col("c.clinica_id"),
        col("cl.clinica_sk"),
        col("pr.profesional_sk"),
        col("sv.servicio_sk"),
        col("c.estado_id"),
        col("c.cita_origen_id"),
        col("c.inicio"),
        col("c.fin"),
        col("c.creada_en"),
        col("c.actualizada_en"),
        col("c.version"),
        col("c.cambio_seq"),
        coalesce(col("cl.zona_horaria"), lit("America/Costa_Rica")).alias("zona_horaria"),
        col("sv.duracion_min").alias("duracion_servicio_min"),
    )
    return validas, rechazadas


def enriquecer_hechos(df_validas: DataFrame, lote_id: str) -> DataFrame:
    """Aplica deduplicación intra-lote por versión y calcula medidas/claves de fecha."""
    w_dedup = Window.partitionBy("clinica_id", "cita_id").orderBy(desc("version"), desc("cambio_seq"))
    sin_duplicados = (
        df_validas.withColumn("_rn", row_number().over(w_dedup))
        .filter(col("_rn") == 1)
        .drop("_rn")
    )

    inicio_local = from_utc_timestamp(col("inicio"), col("zona_horaria"))
    creacion_local = from_utc_timestamp(col("creada_en"), col("zona_horaria"))

    estado_codigo = (
        when(col("estado_id") == 1, lit("RESERVADA"))
        .when(col("estado_id") == 2, lit("ATENDIDA"))
        .when(col("estado_id") == 3, lit("AUSENTE"))
        .when(col("estado_id") == 4, lit("CANCELADA"))
        .when(col("estado_id") == 5, lit("REPROGRAMADA"))
        .otherwise(lit("DESCONOCIDO"))
    )

    return sin_duplicados.select(
        col("cita_id"),
        col("clinica_id"),
        col("clinica_sk"),
        col("profesional_sk"),
        col("servicio_sk"),
        col("estado_id"),
        estado_codigo.alias("estado_codigo"),
        col("cita_origen_id"),
        col("inicio").alias("inicio_utc"),
        col("fin").alias("fin_utc"),
        col("creada_en").alias("creada_en_utc"),
        col("actualizada_en").alias("actualizada_en_utc"),
        to_date(inicio_local).alias("fecha_inicio_local"),
        to_date(creacion_local).alias("fecha_creacion_local"),
        date_format(inicio_local, "yyyyMMdd").cast(IntegerType()).alias("fecha_inicio_sk"),
        date_format(creacion_local, "yyyyMMdd").cast(IntegerType()).alias("fecha_creacion_sk"),
        date_format(inicio_local, "yyyy-MM").alias("anio_mes"),
        ((unix_timestamp(col("fin")) - unix_timestamp(col("inicio"))) / 60.0).cast(IntegerType()).alias("duracion_min"),
        ((unix_timestamp(col("inicio")) - unix_timestamp(col("creada_en"))) / 3600.0).alias("anticipacion_horas"),
        (col("estado_id") == 2).cast(IntegerType()).alias("es_atendida"),
        (col("estado_id") == 3).cast(IntegerType()).alias("es_ausente"),
        (col("estado_id") == 4).cast(IntegerType()).alias("es_cancelada"),
        (col("estado_id") == 5).cast(IntegerType()).alias("es_reprogramada"),
        col("version"),
        col("cambio_seq"),
        lit(lote_id).alias("lote_id"),
        current_timestamp().alias("procesado_en"),
    )


def combinar_con_warehouse_por_particion(
    spark: SparkSession, df_lote: DataFrame
) -> tuple[DataFrame, list[str]]:
    """
    Reconstruye únicamente las particiones (anio_mes) afectadas por el lote,
    garantizando que una versión antigua no revierta un estado más reciente (E2-5, E2-8).
    """
    ruta_fact = os.path.join(config.WAREHOUSE_DIR, "fact_cita")
    particiones_lote = {r["anio_mes"] for r in df_lote.select("anio_mes").distinct().collect()}

    if not _tiene_parquet(ruta_fact):
        return df_lote, sorted(particiones_lote)

    df_wh = spark.read.parquet(ruta_fact)

    # Detectar si alguna cita del lote estaba previamente en otra partición (ej. cambio de fecha)
    particiones_previas = {
        r["anio_mes"]
        for r in df_wh.join(
            df_lote.select("clinica_id", "cita_id").distinct(),
            on=["clinica_id", "cita_id"],
            how="inner",
        )
        .select("anio_mes")
        .distinct()
        .collect()
    }

    particiones_afectadas = sorted(particiones_lote | particiones_previas)
    if not particiones_afectadas:
        return df_lote, []

    df_prev_afectado = df_wh.filter(col("anio_mes").isin(particiones_afectadas))

    # Unión y selección de la versión más reciente por (clinica_id, cita_id)
    combinado = df_prev_afectado.unionByName(df_lote)
    w_version = Window.partitionBy("clinica_id", "cita_id").orderBy(desc("version"), desc("cambio_seq"))
    reconstruido = (
        combinado.withColumn("_rn", row_number().over(w_version))
        .filter(col("_rn") == 1)
        .drop("_rn")
    )
    return reconstruido, particiones_afectadas


# ---------- Proceso principal ----------
def procesar_lote(spark: SparkSession, lote_id: str) -> None:
    carpeta_crudos = os.path.join(config.CRUDOS_DIR, lote_id)
    staging_final = os.path.join(config.STAGING_DIR, lote_id)
    staging_tmp = staging_final + ".tmp"

    if os.path.exists(staging_tmp):
        shutil.rmtree(staging_tmp)
    if os.path.exists(staging_final):
        shutil.rmtree(staging_final)
    os.makedirs(staging_tmp, exist_ok=True)

    # 1. Leer citas crudas del lote
    df_citas_raw = (
        spark.read.schema(ESQUEMA_CITA)
        .option("timestampFormat", FORMATO_FECHA)
        .json(os.path.join(carpeta_crudos, "cita"))
    )
    total_leidas = df_citas_raw.count()

    # 2. Construir dimensiones con claves sustitutas estables
    dims = construir_dimensiones(spark, carpeta_crudos)

    # 3. Validar reglas de calidad y separar cuarentena
    df_validas, df_rechazadas = validar_y_separar_cuarentena(
        df_citas_raw,
        dims["dim_clinica"],
        dims["dim_profesional"],
        dims["dim_servicio"],
    )
    total_rechazadas = df_rechazadas.count()
    if total_rechazadas > 0:
        ruta_cuarentena = os.path.join(config.CUARENTENA_DIR, lote_id)
        if os.path.exists(ruta_cuarentena):
            shutil.rmtree(ruta_cuarentena)
        df_rechazadas.write.mode("overwrite").parquet(ruta_cuarentena)

    # 4. Transformar hechos del lote y reconstruir particiones afectadas
    df_hechos_lote = enriquecer_hechos(df_validas, lote_id)
    total_validas_unicas = df_hechos_lote.count()

    df_hechos_reconstruidos, particiones_afectadas = combinar_con_warehouse_por_particion(
        spark, df_hechos_lote
    )
    dims["dim_fecha"] = construir_dim_fecha(spark, df_hechos_reconstruidos)

    # 5. Persistir dimensiones y hechos preparados en staging
    for nombre_dim, df_dim in dims.items():
        df_dim.write.mode("overwrite").parquet(os.path.join(staging_tmp, nombre_dim))

    if particiones_afectadas:
        (
            df_hechos_reconstruidos.write.mode("overwrite")
            .partitionBy("anio_mes")
            .parquet(os.path.join(staging_tmp, "fact_cita"))
        )

    manifiesto_salida = {
        "lote_id": lote_id,
        "estado": "LISTO_PARA_PUBLICAR",
        "leidas": total_leidas,
        "validas_unicas": total_validas_unicas,
        "rechazadas_cuarentena": total_rechazadas,
        "particiones_afectadas": particiones_afectadas,
        "dimensiones": {k: v.count() for k, v in dims.items()},
    }
    with open(os.path.join(staging_tmp, "manifiesto_transform.json"), "w", encoding="utf-8") as f:
        json.dump(manifiesto_salida, f, indent=2)
        f.flush()
        os.fsync(f.fileno())

    os.rename(staging_tmp, staging_final)
    guardar_checkpoint_transform(lote_id, manifiesto_salida)
    print(
        f"OK transform {lote_id}: leidas={total_leidas}, validas={total_validas_unicas}, "
        f"cuarentena={total_rechazadas}, particiones={particiones_afectadas}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Transformación PySpark MediCitas")
    parser.add_argument("--lote-id", default=None, help="Procesar un lote específico (opcional)")
    args = parser.parse_args()

    spark = crear_spark()
    try:
        lotes = obtener_lotes_pendientes(args.lote_id)
        if not lotes:
            print("No hay lotes nuevos pendientes de transformar.")
            return
        for lote_id in lotes:
            procesar_lote(spark, lote_id)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()