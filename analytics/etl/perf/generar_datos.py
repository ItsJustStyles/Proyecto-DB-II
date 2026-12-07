"""Generador del conjunto de datos de rendimiento (E2-12).

    python generar_datos.py --citas 200000 --semilla 42 [--clinicas 3] [--periodos 12]

Crea la base `medicitas_perf` con el mismo esquema estrella del warehouse real
(hechos por mes + dimensiones con clave sustituta) para medir consultas sin tocar
`medicitas_dw`. El volumen y la semilla se ajustan por linea de comandos.
"""
import argparse
import os
import random
from datetime import datetime, timedelta, timezone

from pyspark.sql import SparkSession

DB = os.getenv("PERF_DATABASE", "medicitas_perf")
RAIZ = os.getenv("PERF_DIR", "/datos/warehouse_perf")
MESES = ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06",
         "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12")
ESTADOS = ("RESERVADA", "ATENDIDA", "AUSENTE", "CANCELADA", "REPROGRAMADA")
PESOS = (35, 45, 10, 8, 2)


def crear_spark():
    builder = (
        SparkSession.builder.appName("generar-rendimiento")
        .master("local[2]")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
    )
    uri = os.getenv("HIVE_METASTORE_URI", "")
    if uri:
        builder = (
            builder.config("hive.metastore.uris", uri)
            .config("spark.sql.catalogImplementation", "hive")
            .enableHiveSupport()
        )
    return builder.getOrCreate()


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera el conjunto de datos de rendimiento")
    parser.add_argument("--citas", type=int, default=200000, help="numero de citas a generar")
    parser.add_argument("--semilla", type=int, default=42, help="semilla del generador")
    parser.add_argument("--clinicas", type=int, default=3, help="numero de clinicas")
    parser.add_argument("--periodos", type=int, default=12, help="numero de meses")
    parser.add_argument("--profesionales", type=int, default=8, help="profesionales por clinica")
    parser.add_argument("--servicios", type=int, default=4, help="servicios por clinica")
    args = parser.parse_args()

    aleatorio = random.Random(args.semilla)
    periodos = MESES[: args.periodos]
    spark = crear_spark()
    try:
        clinicas = [(c, f"Clinica {c}", "America/Costa_Rica", True, c) for c in range(1, args.clinicas + 1)]
        profesionales = []
        servicios = []
        for c, _, _, _, _ in clinicas:
            for p in range(1, args.profesionales + 1):
                profesionales.append((c, p, f"Profesional {p} clinica {c}", p % 3 + 1,
                                      f"Especialidad {p % 3 + 1}", True, c * 1000 + p))
            for s in range(1, args.servicios + 1):
                servicios.append((c, s, f"Servicio {s} clinica {c}", s % 3 + 1,
                                  f"Especialidad {s % 3 + 1}", 30, True, c * 1000 + s))

        base = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
        filas = []
        for i in range(args.citas):
            clinica_id = aleatorio.randint(1, args.clinicas)
            profesional_id = aleatorio.randint(1, args.profesionales)
            servicio_id = aleatorio.randint(1, args.servicios)
            estado = aleatorio.choices(ESTADOS, weights=PESOS, k=1)[0]
            anio_mes = periodos[i % len(periodos)]
            inicio = base + timedelta(
                days=aleatorio.randint(0, 364), hours=aleatorio.randint(0, 9),
                minutes=aleatorio.choice((0, 15, 30, 45)),
            )
            anticipacion = round(aleatorio.uniform(1, 240), 2)
            creada = inicio - timedelta(hours=anticipacion)
            filas.append((
                i + 1, clinica_id, clinica_id, clinica_id * 1000 + profesional_id, clinica_id * 1000 + servicio_id,
                ESTADOS.index(estado) + 1, estado, None, inicio, inicio + timedelta(minutes=30),
                creada, creada, inicio.date(), creada.date(), 0, 0, 30, anticipacion,
                int(estado == "ATENDIDA"), int(estado == "AUSENTE"), int(estado == "CANCELADA"),
                int(estado == "REPROGRAMADA"), 1, i + 1, "lote_perf", datetime.now(timezone.utc),
                anio_mes,
            ))

        esquema_fact = (
            "cita_id long, clinica_id long, clinica_sk long, profesional_sk long, servicio_sk long,"
            " estado_id int, estado_codigo string, cita_origen_id long, inicio_utc timestamp,"
            " fin_utc timestamp, creada_en_utc timestamp, actualizada_en_utc timestamp,"
            " fecha_inicio_local date, fecha_creacion_local date, fecha_inicio_sk int,"
            " fecha_creacion_sk int, duracion_min int, anticipacion_horas double,"
            " es_atendida int, es_ausente int, es_cancelada int, es_reprogramada int,"
            " version int, cambio_seq long, lote_id string, procesado_en timestamp, anio_mes string"
        )

        spark.sql(f"DROP DATABASE IF EXISTS {DB} CASCADE")
        spark.sql(f"CREATE DATABASE {DB} LOCATION '{RAIZ}'")
        spark.sql(f"USE {DB}")
        spark.createDataFrame(
            clinicas, "clinica_id long, nombre string, zona_horaria string, activa boolean, clinica_sk long"
        ).write.mode("overwrite").parquet(f"{RAIZ}/dim_clinica")
        spark.createDataFrame(
            profesionales,
            "clinica_id long, profesional_id long, nombre_profesional string, especialidad_id int,"
            " especialidad string, activo boolean, profesional_sk long",
        ).write.mode("overwrite").parquet(f"{RAIZ}/dim_profesional")
        spark.createDataFrame(
            servicios,
            "clinica_id long, servicio_id long, nombre_servicio string, especialidad_id int,"
            " especialidad string, duracion_min int, activo boolean, servicio_sk long",
        ).write.mode("overwrite").parquet(f"{RAIZ}/dim_servicio")
        spark.createDataFrame(filas, esquema_fact).write.mode("overwrite").partitionBy("anio_mes").parquet(
            f"{RAIZ}/fact_cita"
        )

        spark.sql(f"""
            CREATE EXTERNAL TABLE {DB}.dim_clinica (
                clinica_id BIGINT, nombre STRING, zona_horaria STRING, activa BOOLEAN, clinica_sk BIGINT)
            STORED AS PARQUET LOCATION '{RAIZ}/dim_clinica'
        """)
        spark.sql(f"""
            CREATE EXTERNAL TABLE {DB}.dim_profesional (
                clinica_id BIGINT, profesional_id BIGINT, nombre_profesional STRING, especialidad_id INT,
                especialidad STRING, activo BOOLEAN, profesional_sk BIGINT)
            STORED AS PARQUET LOCATION '{RAIZ}/dim_profesional'
        """)
        spark.sql(f"""
            CREATE EXTERNAL TABLE {DB}.dim_servicio (
                clinica_id BIGINT, servicio_id BIGINT, nombre_servicio STRING, especialidad_id INT,
                especialidad STRING, duracion_min INT, activo BOOLEAN, servicio_sk BIGINT)
            STORED AS PARQUET LOCATION '{RAIZ}/dim_servicio'
        """)
        spark.sql(f"""
            CREATE EXTERNAL TABLE {DB}.fact_cita (
                cita_id BIGINT, clinica_id BIGINT, clinica_sk BIGINT, profesional_sk BIGINT,
                servicio_sk BIGINT, estado_id INT, estado_codigo STRING, cita_origen_id BIGINT,
                inicio_utc TIMESTAMP, fin_utc TIMESTAMP, creada_en_utc TIMESTAMP,
                actualizada_en_utc TIMESTAMP, fecha_inicio_local DATE, fecha_creacion_local DATE,
                fecha_inicio_sk INT, fecha_creacion_sk INT, duracion_min INT, anticipacion_horas DOUBLE,
                es_atendida INT, es_ausente INT, es_cancelada INT, es_reprogramada INT,
                version INT, cambio_seq BIGINT, lote_id STRING, procesado_en TIMESTAMP)
            PARTITIONED BY (anio_mes STRING)
            STORED AS PARQUET LOCATION '{RAIZ}/fact_cita'
        """)
        spark.sql(f"MSCK REPAIR TABLE {DB}.fact_cita")

        total = spark.sql(f"SELECT count(*) AS n FROM {DB}.fact_cita").first()["n"]
        print(
            f"Generado {DB}: {total} citas, {len(clinicas)} clinicas, {len(profesionales)} profesionales, "
            f"{len(servicios)} servicios, {len(periodos)} periodos, semilla {args.semilla}"
        )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()