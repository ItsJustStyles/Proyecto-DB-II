"""Medición de rendimiento antes/después de optimización (E2-12).

Uso:
    python medir_rendimiento.py --repeticiones 5 --clinica-id 1 --anio 2026 --salida-dir /datos/evidencias
"""
import argparse
import csv
import json
import os
import statistics
import time
from datetime import datetime, timezone

from pyspark.sql import SparkSession

DB = os.getenv("PERF_DATABASE", "medicitas_perf")


def crear_spark() -> SparkSession:
    builder = (
        SparkSession.builder.appName("medir-rendimiento-e2-12")
        .master("local[2]")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "8")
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


def ejecutar_variante_a_baseline(spark: SparkSession, clinica_id: int, anio: int):
    """
    Variante A (Inicial / Sin optimizar):
    1. Desactiva BroadcastHashJoin (fuerza SortMergeJoin con shuffle).
    2. Usa SELECT * (sin column pruning) y una función sobre anio_mes que impide
       la poda de particiones (Partition Pruning), escaneando las 12 particiones.
    """
    spark.conf.set("spark.sql.autoBroadcastJoinThreshold", "-1")
    periodos = f"'{anio}-01', '{anio}-02', '{anio}-03'"
    sql = f"""
        SELECT
            p.especialidad,
            f.estado_codigo,
            COUNT(*) AS total_citas,
            SUM(f.es_atendida) AS atendidas,
            SUM(f.es_ausente) AS ausentes,
            SUM(f.es_cancelada) AS canceladas,
            ROUND(AVG(CASE WHEN f.es_reprogramada = 0 THEN f.anticipacion_horas END), 2) AS anticipacion_prom_h
        FROM (
            SELECT * FROM {DB}.fact_cita
        ) f
        JOIN {DB}.dim_clinica c
            ON f.clinica_sk = c.clinica_sk
        JOIN {DB}.dim_profesional p
            ON f.profesional_sk = p.profesional_sk
        WHERE c.clinica_id = {clinica_id}
          AND CONCAT(SUBSTRING(f.anio_mes, 1, 7), '') IN ({periodos})
        GROUP BY p.especialidad, f.estado_codigo
        ORDER BY p.especialidad, f.estado_codigo
    """
    df = spark.sql(sql)
    plan = df._jdf.queryExecution().simpleString()
    t0 = time.perf_counter()
    filas = df.collect()
    duracion_ms = (time.perf_counter() - t0) * 1000.0
    resultado = [
        (
            r["especialidad"],
            r["estado_codigo"],
            int(r["total_citas"]),
            int(r["atendidas"]),
            int(r["ausentes"]),
            int(r["canceladas"]),
            float(r["anticipacion_prom_h"] or 0.0),
        )
        for r in filas
    ]
    return duracion_ms, resultado, plan


def ejecutar_variante_b_optimizada(spark: SparkSession, clinica_id: int, anio: int):
    """
    Variante B (Optimizada):
    1. Predicado sargable directo sobre la columna de partición (anio_mes IN (...)) -> Partition Pruning.
    2. Proyección temprana de columnas necesarias (Column Pruning en Parquet).
    3. BroadcastHashJoin habilitado para dimensiones pequeñas (elimina shuffle en joins).
    """
    spark.conf.set("spark.sql.autoBroadcastJoinThreshold", str(10 * 1024 * 1024))
    periodos = f"'{anio}-01', '{anio}-02', '{anio}-03'"
    sql = f"""
        SELECT
            p.especialidad,
            f.estado_codigo,
            COUNT(*) AS total_citas,
            SUM(f.es_atendida) AS atendidas,
            SUM(f.es_ausente) AS ausentes,
            SUM(f.es_cancelada) AS canceladas,
            ROUND(AVG(CASE WHEN f.es_reprogramada = 0 THEN f.anticipacion_horas END), 2) AS anticipacion_prom_h
        FROM (
            SELECT clinica_sk, profesional_sk, estado_codigo,
                   es_atendida, es_ausente, es_cancelada, es_reprogramada, anticipacion_horas
            FROM {DB}.fact_cita
            WHERE anio_mes IN ({periodos})
        ) f
        JOIN (
            SELECT clinica_sk FROM {DB}.dim_clinica WHERE clinica_id = {clinica_id}
        ) c
            ON f.clinica_sk = c.clinica_sk
        JOIN (
            SELECT profesional_sk, especialidad FROM {DB}.dim_profesional WHERE clinica_id = {clinica_id}
        ) p
            ON f.profesional_sk = p.profesional_sk
        GROUP BY p.especialidad, f.estado_codigo
        ORDER BY p.especialidad, f.estado_codigo
    """
    df = spark.sql(sql)
    plan = df._jdf.queryExecution().simpleString()
    t0 = time.perf_counter()
    filas = df.collect()
    duracion_ms = (time.perf_counter() - t0) * 1000.0
    resultado = [
        (
            r["especialidad"],
            r["estado_codigo"],
            int(r["total_citas"]),
            int(r["atendidas"]),
            int(r["ausentes"]),
            int(r["canceladas"]),
            float(r["anticipacion_prom_h"] or 0.0),
        )
        for r in filas
    ]
    return duracion_ms, resultado, plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark E2-12 sobre medicitas_perf")
    parser.add_argument("--repeticiones", type=int, default=5, help="Ejecuciones por variante (minimo 3)")
    parser.add_argument("--clinica-id", type=int, default=1, help="ID de clinica a filtrar")
    parser.add_argument("--anio", type=int, default=2026, help="Anio de consulta")
    parser.add_argument("--salida-dir", type=str, default="/datos/evidencias", help="Directorio de salida")
    args = parser.parse_args()

    if args.repeticiones < 3:
        raise ValueError("E2-12 requiere al menos 3 ejecuciones por variante.")

    os.makedirs(args.salida_dir, exist_ok=True)
    spark = crear_spark()
    spark.sparkContext.setLogLevel("ERROR")

    try:
        total_citas = spark.sql(f"SELECT COUNT(*) AS n FROM {DB}.fact_cita").first()["n"]
        total_particiones = spark.sql(f"SHOW PARTITIONS {DB}.fact_cita").count()
        print(f"=== Benchmark E2-12 | Base: {DB} | Citas: {total_citas} | Particiones: {total_particiones} ===")

        # Calentamiento (Warm-up JVM y conexion Hive Metastore) - excluido de estadisticas
        spark.catalog.clearCache()
        warmup_ms, _, _ = ejecutar_variante_a_baseline(spark, args.clinica_id, args.anio)
        print(f"[Warm-up JVM/Metastore] {warmup_ms:.2f} ms")

        crudos = []
        tiempos_a, tiempos_b = [], []
        res_a_ref, res_b_ref = None, None
        plan_a, plan_b = "", ""

        for i in range(1, args.repeticiones + 1):
            spark.catalog.clearCache()
            ms_a, res_a, plan_a = ejecutar_variante_a_baseline(spark, args.clinica_id, args.anio)
            tiempos_a.append(ms_a)
            if res_a_ref is None:
                res_a_ref = res_a
            assert res_a == res_a_ref, f"Variante A dio resultados distintos en corrida {i}"
            crudos.append({"variante": "A_sin_poda_ni_broadcast", "corrida": i, "duracion_ms": round(ms_a, 2)})

            spark.catalog.clearCache()
            ms_b, res_b, plan_b = ejecutar_variante_b_optimizada(spark, args.clinica_id, args.anio)
            tiempos_b.append(ms_b)
            if res_b_ref is None:
                res_b_ref = res_b
            assert res_b == res_b_ref, f"Variante B dio resultados distintos en corrida {i}"
            crudos.append({"variante": "B_con_poda_y_broadcast", "corrida": i, "duracion_ms": round(ms_b, 2)})

            print(f"Corrida {i}/{args.repeticiones} -> A (Baseline): {ms_a:.2f} ms | B (Optimizada): {ms_b:.2f} ms")

        assert res_a_ref == res_b_ref, "ERROR: Las variantes produjeron resultados distintos."

        media_a = statistics.mean(tiempos_a)
        mediana_a = statistics.median(tiempos_a)
        desv_a = statistics.stdev(tiempos_a)

        media_b = statistics.mean(tiempos_b)
        mediana_b = statistics.median(tiempos_b)
        desv_b = statistics.stdev(tiempos_b)

        mejora_pct = ((media_a - media_b) / media_a) * 100.0 if media_a > 0 else 0.0

        resumen = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "base_datos": DB,
            "volumen_citas": total_citas,
            "particiones_totales": total_particiones,
            "parametros": {"clinica_id": args.clinica_id, "anio": args.anio, "repeticiones": args.repeticiones},
            "warmup_ms": round(warmup_ms, 2),
            "equivalencia_resultados": True,
            "filas_resultado": len(res_b_ref),
            "muestra_resultado": [
                {
                    "especialidad": r[0],
                    "estado_codigo": r[1],
                    "total_citas": r[2],
                    "atendidas": r[3],
                    "ausentes": r[4],
                    "canceladas": r[5],
                    "anticipacion_prom_h": r[6],
                }
                for r in res_b_ref
            ],
            "variante_A_baseline": {
                "tiempos_ms": [round(x, 2) for x in tiempos_a],
                "media_ms": round(media_a, 2),
                "mediana_ms": round(mediana_a, 2),
                "desviacion_std_ms": round(desv_a, 2),
                "min_ms": round(min(tiempos_a), 2),
                "max_ms": round(max(tiempos_a), 2),
            },
            "variante_B_optimizada": {
                "tiempos_ms": [round(x, 2) for x in tiempos_b],
                "media_ms": round(media_b, 2),
                "mediana_ms": round(mediana_b, 2),
                "desviacion_std_ms": round(desv_b, 2),
                "min_ms": round(min(tiempos_b), 2),
                "max_ms": round(max(tiempos_b), 2),
            },
            "reduccion_tiempo_promedio_pct": round(mejora_pct, 2),
        }

        with open(os.path.join(args.salida_dir, "e2_12_mediciones_crudas.csv"), "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["variante", "corrida", "duracion_ms"])
            writer.writeheader()
            writer.writerows(crudos)

        with open(os.path.join(args.salida_dir, "e2_12_resumen.json"), "w", encoding="utf-8") as f:
            json.dump(resumen, f, indent=2, ensure_ascii=False)

        with open(os.path.join(args.salida_dir, "e2_12_planes_ejecucion.txt"), "w", encoding="utf-8") as f:
            f.write("=== PLAN DE EJECUCION VARIANTE A (BASELINE) ===\n")
            f.write(plan_a + "\n\n")
            f.write("=== PLAN DE EJECUCION VARIANTE B (OPTIMIZADA) ===\n")
            f.write(plan_b + "\n")

        print("\n=== RESUMEN E2-12 ===")
        print(f"Variante A -> Media: {media_a:.2f} ms | Mediana: {mediana_a:.2f} ms | SD: {desv_a:.2f} ms")
        print(f"Variante B -> Media: {media_b:.2f} ms | Mediana: {mediana_b:.2f} ms | SD: {desv_b:.2f} ms")
        print(f"Reduccion promedio: {mejora_pct:.2f}%")
        print(f"Evidencias guardadas en: {args.salida_dir}")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()