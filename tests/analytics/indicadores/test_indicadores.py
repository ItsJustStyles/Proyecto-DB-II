"""
Prueba de los cuatro indicadores (E2-9; CA6).
    tests/analytics/test_indicadores.ps1 lo lanza con: docker compose run ... python -
Crea una base aparte (medicitas_control) con un conjunto de control pequeno, ejecuta los
archivos .sql de analytics/sql/indicadores y compara contra esperados.json (calculado a mano).
No toca medicitas_dw. Al terminar borra la base de control.
"""
import json
import os
import sys
from datetime import datetime, timedelta
from fractions import Fraction

from pyspark.sql import SparkSession

# Constantes
SQL_DIR = os.getenv("SQL_DIR", "/sql")
PRUEBA_DIR = os.getenv("PRUEBA_DIR", "/prueba")
BASE_CONTROL = "medicitas_control"
WAREHOUSE_CONTROL = os.getenv("WAREHOUSE_CONTROL", "/datos/warehouse_control")
TOLERANCIA = 1e-9

fallos = 0


def verificar(nombre, condicion, detalle=""):
    global fallos
    if condicion:
        print(f"[PASA]  {nombre}")
    else:
        print(f"[FALLA] {nombre}")
        if detalle:
            print(f"        {detalle}")
        fallos += 1


# ---------- Conjunto de control ----------
# (cita_id, clinica, profesional_sk, servicio_sk, estado_id, cita_origen_id, inicio, anticipacion_h)
ESTADOS = {1: "RESERVADA", 2: "ATENDIDA", 3: "AUSENTE", 4: "CANCELADA", 5: "REPROGRAMADA"}
CITAS = [
    (1, 1, 1, 1, 2, None, datetime(2026, 11, 10, 15), 24),
    (2, 1, 1, 1, 2, None, datetime(2026, 11, 11, 15), 48),
    (3, 1, 1, 1, 3, None, datetime(2026, 11, 12, 15), 72),
    (4, 1, 2, 2, 4, None, datetime(2026, 11, 13, 15), 10),
    (5, 1, 2, 2, 5, None, datetime(2026, 11, 14, 15), 5),     # reprogramada (original)
    (6, 1, 2, 2, 1, 5,    datetime(2026, 11, 20, 15), 100),   # nueva cita nacida de la 5
    (7, 1, 1, 1, 2, None, datetime(2026, 12, 3, 15), 12),
    (8, 1, 1, 1, 2, None, datetime(2026, 12, 4, 15), 36),
    (9, 1, 1, 1, 2, None, datetime(2026, 12, 5, 15), 24),
    (10, 2, 3, 3, 3, None, datetime(2026, 11, 10, 15), 20),
    (11, 2, 3, 3, 3, None, datetime(2026, 11, 11, 15), 40),
    (12, 2, 3, 3, 4, None, datetime(2026, 11, 12, 15), 8),
    (13, 3, 4, 4, 1, None, datetime(2026, 11, 10, 15), 50),
    (14, 3, 4, 4, 5, None, datetime(2026, 11, 11, 15), 30),
    (15, 3, 4, 4, 5, None, datetime(2026, 12, 7, 15), 6),
]
CLINICAS = [(1, "Clinica Norte", 1), (2, "Clinica Sur", 2), (3, "Clinica Este", 3)]
PROFESIONALES = [(1, 1, "Dra. Mora", 1), (1, 2, "Dr. Rojas", 2),
                 (2, 3, "Dra. Vega", 3), (3, 4, "Dr. Soto", 4)]
SERVICIOS = [(1, 1, "Consulta general", 1), (1, 2, "Pediatria", 2),
             (2, 3, "Consulta general", 3), (3, 4, "Dermatologia", 4)]


def crear_spark():
    b = (SparkSession.builder.appName("prueba-indicadores").master("local[2]")
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false"))
    uri = os.getenv("HIVE_METASTORE_URI", "")
    if uri:
        b = (b.config("hive.metastore.uris", uri)
             .config("spark.sql.catalogImplementation", "hive")
             .config("spark.sql.warehouse.dir", WAREHOUSE_CONTROL)
             .enableHiveSupport())
    return b.getOrCreate(), bool(uri)


def cargar_control(spark, con_hive):
    spark.sql(f"DROP DATABASE IF EXISTS {BASE_CONTROL} CASCADE")
    if con_hive:
        spark.sql(f"CREATE DATABASE {BASE_CONTROL} LOCATION '{WAREHOUSE_CONTROL}'")
    else:
        spark.sql(f"CREATE DATABASE {BASE_CONTROL}")
    spark.sql(f"USE {BASE_CONTROL}")

    def guardar(df, nombre, particion=None):
        w = df.write.mode("overwrite").format("parquet")
        if particion:
            w = w.partitionBy(particion)
        w.saveAsTable(nombre)

    guardar(spark.createDataFrame(
        [(cid, n, "America/Costa_Rica", True, sk) for cid, n, sk in CLINICAS],
        "clinica_id long, nombre string, zona_horaria string, activa boolean, clinica_sk long"),
        "dim_clinica")
    guardar(spark.createDataFrame(
        [(c, p, n, 1, "Medicina", True, sk) for c, p, n, sk in PROFESIONALES],
        "clinica_id long, profesional_id long, nombre_profesional string, especialidad_id int,"
        " especialidad string, activo boolean, profesional_sk long"), "dim_profesional")
    guardar(spark.createDataFrame(
        [(c, s, n, 1, "Medicina", 30, True, sk) for c, s, n, sk in SERVICIOS],
        "clinica_id long, servicio_id long, nombre_servicio string, especialidad_id int,"
        " especialidad string, duracion_min int, activo boolean, servicio_sk long"), "dim_servicio")

    filas = []
    for cid, cl, prof, serv, est, origen, inicio, antic in CITAS:
        creada = inicio - timedelta(hours=antic)
        filas.append((
            cid, cl, cl, prof, serv, est, ESTADOS[est], origen, inicio, inicio + timedelta(minutes=30),
            creada, creada, inicio.date(), creada.date(), 0, 0, 30, float(antic),
            int(est == 2), int(est == 3), int(est == 4), int(est == 5),
            1, cid, "lote_control", datetime(2026, 12, 8, 2), inicio.strftime("%Y-%m")))
    esquema = ("cita_id long, clinica_id long, clinica_sk long, profesional_sk long, servicio_sk long,"
               " estado_id int, estado_codigo string, cita_origen_id long, inicio_utc timestamp,"
               " fin_utc timestamp, creada_en_utc timestamp, actualizada_en_utc timestamp,"
               " fecha_inicio_local date, fecha_creacion_local date, fecha_inicio_sk int,"
               " fecha_creacion_sk int, duracion_min int, anticipacion_horas double,"
               " es_atendida int, es_ausente int, es_cancelada int, es_reprogramada int,"
               " version int, cambio_seq long, lote_id string, procesado_en timestamp, anio_mes string")
    guardar(spark.createDataFrame(filas, esquema), "fact_cita", particion="anio_mes")

    guardar(spark.createDataFrame(
        [("lote_viejo", datetime(2026, 12, 1, 2), 5, 5, 0, 1),
         ("lote_control", datetime(2026, 12, 8, 2), 15, 15, 0, 2)],
        "lote_id string, actualizado_en_utc timestamp, citas_leidas long, citas_validas long,"
        " citas_cuarentena long, particiones_actualizadas int"), "etl_control_cargas")

    # Gate de consultas: los indicadores solo devuelven filas si la publicacion esta disponible.
    guardar(spark.createDataFrame(
        [("DISPONIBLE", 1)], "estado string, consultas_habilitadas int"),
        "etl_estado_publicacion")


def correr(spark, archivo):
    with open(os.path.join(SQL_DIR, "indicadores", archivo), encoding="utf-8") as f:
        texto = f.read().strip().rstrip(";")
    return [r.asDict() for r in spark.sql(texto).collect()]


def fraccion(txt):
    return None if txt is None else Fraction(txt)


def agregar(filas, clave_fn, num, den):
    """SUM(num)/SUM(den) por clave; None si el denominador es 0 o nulo."""
    acum = {}
    for r in filas:
        k = clave_fn(r)
        n, d = acum.get(k, (0, 0))
        acum[k] = (n + (r[num] or 0), d + (r[den] or 0))
    return {k: (None if d == 0 else n / d) for k, (n, d) in acum.items()}


def iguales(obtenido, esperado):
    if esperado is None:
        return obtenido is None
    return obtenido is not None and abs(obtenido - float(esperado)) < TOLERANCIA


def comparar(nombre, obtenidos, esperados):
    malos = []
    for k, esp in esperados.items():
        if not iguales(obtenidos.get(k, "FALTA"), fraccion(esp)):
            malos.append(f"{k}: obtenido={obtenidos.get(k, 'FALTA')} esperado={esp}")
    sobran = [k for k in obtenidos if k not in esperados]
    if sobran:
        malos.append(f"claves no esperadas: {sobran}")
    verificar(nombre, not malos, "; ".join(malos))


def main():
    spark, con_hive = crear_spark()
    esp = json.load(open(os.path.join(PRUEBA_DIR, "esperados.json"), encoding="utf-8"))
    try:
        cargar_control(spark, con_hive)
        por_cm = lambda r: f"{r['clinica_id']}|{r['anio_mes']}"

        # (a) conteos por estado
        a = correr(spark, "a_citas_por_estado.sql")
        obtenido = {}
        for r in a:
            obtenido.setdefault(por_cm(r), {})
            obtenido[por_cm(r)][r["estado"]] = obtenido[por_cm(r)].get(r["estado"], 0) + r["citas"]
        verificar("a1. Citas por estado y periodo coinciden con lo calculado a mano",
                  obtenido == esp["estados"], f"obtenido={obtenido}")
        verificar("a2. Ninguna cita se pierde ni se duplica por los JOIN",
                  sum(r["citas"] for r in a) == esp["total_citas"],
                  f"suma={sum(r['citas'] for r in a)} esperado={esp['total_citas']}")
        verificar("a3. REPROGRAMADA aparece como estado propio, distinto de CANCELADA",
                  any(r["estado"] == "REPROGRAMADA" for r in a)
                  and obtenido["1|2026-11"]["CANCELADA"] == 1)

        # (b) ausentismo, (c) cancelacion, (d) anticipacion a nivel clinica x periodo
        b = correr(spark, "b_tasa_ausentismo.sql")
        c = correr(spark, "c_tasa_cancelacion.sql")
        d = correr(spark, "d_anticipacion_promedio.sql")
        comparar("b1. Ausentismo por clinica y periodo (SUM/SUM, incluye denominadores nulos)",
                 agregar(b, por_cm, "ausentes", "atendidas_y_ausentes"), esp["ausentismo"])
        comparar("c1. Cancelacion por clinica y periodo (excluye reprogramadas)",
                 agregar(c, por_cm, "canceladas", "base_sin_reprogramadas"), esp["cancelacion"])
        comparar("d1. Anticipacion promedio por clinica y periodo (excluye reprogramadas)",
                 agregar(d, por_cm, "horas_total", "citas_consideradas"), esp["anticipacion"])

        # Desglose por profesional (clinica 1, 2026-11)
        pp = esp["por_profesional_clinica1_2026-11"]
        sel = lambda filas: [r for r in filas if r["clinica_id"] == 1 and r["anio_mes"] == "2026-11"]
        por_prof = lambda r: r["profesional"]
        comparar("b2. Ausentismo por profesional",
                 agregar(sel(b), por_prof, "ausentes", "atendidas_y_ausentes"),
                 {k: v["ausentismo"] for k, v in pp.items()})
        comparar("c2. Cancelacion por profesional",
                 agregar(sel(c), por_prof, "canceladas", "base_sin_reprogramadas"),
                 {k: v["cancelacion"] for k, v in pp.items()})
        comparar("d2. Anticipacion por profesional",
                 agregar(sel(d), por_prof, "horas_total", "citas_consideradas"),
                 {k: v["anticipacion"] for k, v in pp.items()})

        # Casos sin datos: la columna de la consulta debe ser NULL, no 0
        fila_c3 = [r for r in b if r["clinica_id"] == 3 and r["anio_mes"] == "2026-11"][0]
        verificar("b3. Denominador cero devuelve NULL en la propia consulta (no 0)",
                  fila_c3["tasa_ausentismo"] is None, str(fila_c3))
        fila_c3d = [r for r in d if r["clinica_id"] == 3 and r["anio_mes"] == "2026-12"][0]
        verificar("d3. Sin citas consideradas devuelve NULL (no 0)",
                  fila_c3d["anticipacion_prom_horas"] is None, str(fila_c3d))

        # La clinica NO es el promedio de las tasas por profesional (error tipico de Superset)
        tasas = [r["tasa_cancelacion"] for r in sel(c) if r["tasa_cancelacion"] is not None]
        promedio_de_tasas = sum(tasas) / len(tasas)
        correcta = agregar(c, por_cm, "canceladas", "base_sin_reprogramadas")["1|2026-11"]
        verificar("c3. SUM/SUM (0.2) difiere del promedio de tasas por profesional (0.25)",
                  abs(correcta - 0.2) < TOLERANCIA and abs(promedio_de_tasas - 0.25) < TOLERANCIA,
                  f"suma/suma={correcta} promedio_de_tasas={promedio_de_tasas}")

        # Periodo vacio
        cl, mes = esp["periodo_vacio"].split("|")
        vacio = [r for r in a + b + c + d if str(r["clinica_id"]) == cl and r["anio_mes"] == mes]
        verificar("e1. Un periodo sin citas no devuelve filas (el dashboard muestra 'sin datos')",
                  not vacio)

        # Ultima actualizacion (una fila por clinica para que el RLS de Superset aplique)
        e = correr(spark, "e_ultima_actualizacion.sql")
        verificar("e2. La ultima actualizacion es la del lote mas reciente (una fila por clinica)",
                  len(e) == 3
                  and all(r["ultimo_lote"] == "lote_control"
                          and r["actualizado_en_utc"] == datetime(2026, 12, 8, 2) for r in e),
                  str(e))

        # El gate de publicacion deshabilita las consultas mientras el warehouse no esta integro
        spark.sql("INSERT OVERWRITE etl_estado_publicacion VALUES ('PUBLICANDO', 0)")
        bloqueado = correr(spark, "a_citas_por_estado.sql")
        verificar("e3. Con una publicacion en curso las consultas no devuelven datos",
                  not bloqueado, str(bloqueado))
        spark.sql("INSERT OVERWRITE etl_estado_publicacion VALUES ('DISPONIBLE', 1)")
    finally:
        spark.sql(f"DROP DATABASE IF EXISTS {BASE_CONTROL} CASCADE")
        spark.stop()

    if fallos == 0:
        print("\nTodo paso.")
        sys.exit(0)
    print(f"\n{fallos} verificaciones fallaron.")
    sys.exit(1)


main()