"""CA2, CA3, CA4 y CA5: recorrido API -> OLTP -> warehouse, repeticion, publicacion recuperable y cuarentena.

    Se ejecuta dentro del contenedor etl-worker con el stack levantado:
        python test_pipeline_completo.py

Cubre:
  CA2. Una cita creada y cancelada desde la API aparece en el warehouse.
  CA3. Repetir el pipeline deja los mismos hechos y los mismos indicadores.
  CA4. Una publicacion interrumpida bloquea las consultas y se recupera sin perder citas ajenas.
  CA5. Un registro invalido queda en cuarentena con motivo y no llega al warehouse.
"""
import glob
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from pyspark.sql import SparkSession

API = os.getenv("API_URL", "http://app:8000")
TOKEN_URL = os.getenv(
    "TOKEN_URL",
    "http://keycloak:8080/realms/medicitas/protocol/openid-connect/token",
)
CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "medicitas-api")
PASSWORD = os.getenv("MEDICITAS_TEST_PASSWORD", "Medicitas123!")
USUARIO = os.getenv("MEDICITAS_TEST_USER", "admin1")
DATOS_DIR = os.getenv("DATOS_DIR", "/datos")
SQL_DIR = os.getenv("SQL_DIR", "/sql")
DW = os.getenv("DW_DATABASE", "medicitas_dw")
CITA_INVALIDA = 999999
ETL_DIR = "/opt/etl"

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


# ---------------------------------------------------------------- API
def api(method, path, token=None, cuerpo=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(f"{API}{path}", data=datos, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            texto = r.read().decode()
            return r.status, (json.loads(texto) if texto else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]


def pedir_token():
    datos = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": CLIENT_ID,
            "username": USUARIO,
            "password": PASSWORD,
        }
    ).encode()
    with urllib.request.urlopen(
        urllib.request.Request(TOKEN_URL, data=datos), timeout=30
    ) as r:
        return json.loads(r.read())["access_token"]


# ---------------------------------------------------------------- Spark / warehouse
def crear_spark():
    builder = (
        SparkSession.builder.appName("prueba-pipeline")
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


TABLAS = ("fact_cita", "dim_clinica", "dim_profesional", "dim_servicio", "etl_estado_publicacion")


def refrescar(spark):
    """Spark cachea el listado de archivos; tras una publicacion hay que releerlo."""
    for tabla in TABLAS:
        try:
            spark.catalog.refreshTable(f"{DW}.{tabla}")
        except Exception:  # noqa: BLE001
            pass


def hechos(spark):
    """cita_id -> (clinica_id, estado_codigo, anio_mes, version)"""
    refrescar(spark)
    filas = spark.sql(
        f"SELECT cita_id, clinica_id, estado_codigo, anio_mes, version FROM {DW}.fact_cita"
    ).collect()
    return {
        int(f["cita_id"]): (
            int(f["clinica_id"]),
            f["estado_codigo"],
            f["anio_mes"],
            int(f["version"]),
        )
        for f in filas
    }


def indicador(spark, archivo):
    refrescar(spark)
    with open(os.path.join(SQL_DIR, "indicadores", archivo), encoding="utf-8") as f:
        sql = f.read().strip().rstrip(";")
    return [tuple(r) for r in spark.sql(sql).collect()]


def estado_publicacion():
    with open(os.path.join(DATOS_DIR, "checkpoint", "estado_publicacion.json"), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- pipeline
def correr(script, extra_env=None):
    env = dict(os.environ)
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, script],
        cwd=ETL_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def ultimo_lote_crudo():
    lotes = sorted(glob.glob(os.path.join(DATOS_DIR, "crudos", "lote_*")))
    lotes = [l for l in lotes if not l.endswith(".tmp")]
    return lotes[-1] if lotes else None


def inyectar_registro_invalido(lote):
    """Agrega al lote crudo una cita con estado fuera de catalogo (debe ir a cuarentena)."""
    inicio = datetime(2026, 12, 20, 15, 0, 0, tzinfo=timezone.utc).isoformat()
    registro = {
        "cita_id": CITA_INVALIDA,
        "clinica_id": 1,
        "profesional_id": 1,
        "servicio_id": 1,
        "estado_id": 99,
        "cita_origen_id": None,
        "inicio": inicio,
        "fin": inicio,
        "creada_en": inicio,
        "actualizada_en": inicio,
        "version": 1,
        "cambio_seq": 999999999,
    }
    with open(os.path.join(lote, "cita", "registro_invalido.json"), "w", encoding="utf-8") as f:
        json.dump(registro, f)


def main():
    print("=== Pipeline completo (CA2, CA3, CA4, CA5) ===")
    spark = crear_spark()
    spark.sql(f"USE {DW}")
    try:
        # ---------------- CA2: recorrido real desde la API ----------------
        token = pedir_token()
        verificar("1. La API de MediCitas autentica con el token de Keycloak", bool(token))

        estado_prof, profesionales = api("GET", "/api/v1/profesionales", token)
        estado_serv, servicios = api("GET", "/api/v1/servicios", token)
        estado_pac, pacientes = api("GET", "/api/v1/pacientes", token)
        profesionales = profesionales if isinstance(profesionales, list) else []
        servicios = servicios if isinstance(servicios, list) else []
        pacientes = pacientes if isinstance(pacientes, list) else []
        profesional = next((p for p in profesionales if p.get("servicios")), None)
        verificar(
            "2. El administrador de clinica lista profesionales, servicios y pacientes",
            bool(profesional and servicios and pacientes),
            f"prof={estado_prof}/{len(profesionales)} serv={estado_serv}/{len(servicios)} "
            f"pac={estado_pac}/{len(pacientes)}",
        )
        if not (profesional and servicios and pacientes):
            return

        servicio_id = profesional["servicios"][0]
        paciente_id = pacientes[0]["paciente_id"]
        profesional_id = profesional["profesional_id"]

        espacio = None
        for offset in range(1, 46):
            dia = date.today() + timedelta(days=offset)
            estado, cuerpo = api(
                "GET",
                f"/api/v1/profesionales/{profesional_id}/disponibilidad"
                f"?fecha={dia.isoformat()}&servicio_id={servicio_id}",
                token,
            )
            if estado == 200 and cuerpo.get("espacios"):
                espacio = cuerpo["espacios"][0]
                break
        verificar("3. La API ofrece espacios libres para reservar", bool(espacio))
        if isinstance(espacio, dict):
            espacio = espacio.get("inicio", espacio.get("inicio_utc"))

        estado, cita = api(
            "POST",
            "/api/v1/citas",
            token,
            {
                "paciente_id": paciente_id,
                "profesional_id": profesional_id,
                "servicio_id": servicio_id,
                "inicio": espacio,
            },
        )
        verificar("4. La API reserva la cita (201)", estado == 201, f"{estado}: {cita}")
        if estado != 201:
            return
        cita_id = cita["cita_id"]

        estado, cancelada = api(
            "POST", f"/api/v1/citas/{cita_id}/cancelar", token, {"motivo": "Prueba automatizada CA2"}
        )
        verificar("5. La API cancela la cita con motivo", estado == 200, f"{estado}: {cancelada}")

        # ---------------- Estado inicial del warehouse ----------------
        antes = hechos(spark)
        indicadores_antes = indicador(spark, "a_citas_por_estado.sql")
        verificar(
            "6. El warehouse tiene hechos publicados antes de la prueba", bool(antes), str(antes)
        )

        # ---------------- Extraccion y transformacion ----------------
        r = correr("extract.py")
        verificar("7. La extraccion termina bien", r.returncode == 0, r.stderr[-300:])
        lote = ultimo_lote_crudo()
        verificar("8. El lote crudo queda completo en la zona de datos", bool(lote), str(lote))
        if not lote:
            return

        inyectar_registro_invalido(lote)
        r = correr("transform.py")
        verificar("9. La transformacion termina bien", r.returncode == 0, r.stderr[-300:])
        manifiesto = json.load(
            open(os.path.join(DATOS_DIR, "staging", os.path.basename(lote), "manifiesto_transform.json"), encoding="utf-8")
        )
        verificar(
            "10. El registro invalido queda en cuarentena con motivo",
            manifiesto.get("rechazadas_cuarentena", 0) == 1,
            str(manifiesto),
        )
        cuarentena = glob.glob(
            os.path.join(DATOS_DIR, "cuarentena", os.path.basename(lote), "*.parquet")
        )
        motivos = []
        if cuarentena:
            motivos = [
                f["motivo_rechazo"]
                for f in spark.read.parquet(cuarentena[0]).collect()
            ]
        verificar(
            "11. La cuarentena explica el motivo del rechazo",
            any("estado_id fuera de catalogo" in m for m in motivos),
            str(motivos),
        )

        # ---------------- CA4: publicacion interrupted ----------------
        r = correr("load.py", {"FALLAR_EN_PUBLICACION": "1"})
        verificar("12. La publicacion simulada falla", r.returncode != 0, r.stdout[-300:])
        estado = estado_publicacion()
        verificar(
            "13. El estado registra la publicacion fallida y bloqueada",
            estado.get("estado") == "FALLIDO_BLOQUEADO"
            and estado.get("consultas_habilitadas") is False,
            str(estado),
        )
        verificar(
            "14. Se registran las particiones pendientes y completadas",
            "particiones_pendientes" in estado and "particiones_completadas" in estado,
            str(estado),
        )
        refrescar(spark)
        gate = spark.sql(f"SELECT consultas_habilitadas FROM {DW}.etl_estado_publicacion").collect()
        verificar(
            "15. El gate de consultas queda deshabilitado",
            bool(gate) and int(gate[0][0]) == 0,
            str([tuple(g) for g in gate]),
        )
        bloqueado = indicador(spark, "a_citas_por_estado.sql")
        verificar(
            "16. Las consultas no devuelven datos mientras la publicacion esta fallida",
            bloqueado == [],
            str(bloqueado),
        )

        # ---------------- Recuperacion ----------------
        r = correr("load.py")
        verificar("17. La recuperacion vuelve a publicar el lote", r.returncode == 0, r.stderr[-300:])
        estado = estado_publicacion()
        verificar(
            "18. El estado vuelve a disponible",
            estado.get("consultas_habilitadas") is True,
            str(estado),
        )
        refrescar(spark)
        gate = spark.sql(f"SELECT consultas_habilitadas FROM {DW}.etl_estado_publicacion").collect()
        verificar(
            "19. El gate de consultas se rehabilita",
            bool(gate) and int(gate[0][0]) == 1,
            str([tuple(g) for g in gate]),
        )
        recuperados = indicador(spark, "a_citas_por_estado.sql")
        verificar("20. Las consultas vuelven a responder", bool(recuperados), str(recuperados))

        despues = hechos(spark)
        verificar(
            "21. Ninguna cita ajena al lote desaparece tras la recuperacion",
            set(antes).issubset(set(despues)),
            f"faltan={sorted(set(antes) - set(despues))}",
        )
        verificar(
            "22. La cita cancelada desde la API aparece CANCELADA en el warehouse",
            despues.get(cita_id, (None, None))[1] == "CANCELADA",
            str(despues.get(cita_id)),
        )
        verificar(
            "23. El registro invalido nunca llega al warehouse",
            CITA_INVALIDA not in despues,
            str(despues.get(CITA_INVALIDA)),
        )
        verificar(
            "24. Cada cita aparece una sola vez (no hay duplicados por identificador)",
            len(despues) == len(set(despues)),
            f"{len(despues)} hechos",
        )

        # ---------------- CA3: repeticion ----------------
        r = correr("extract.py")
        verificar("25. La extraccion repetida termina bien", r.returncode == 0, r.stderr[-300:])
        r = correr("transform.py")
        verificar("26. La transformacion repetida termina bien", r.returncode == 0, r.stderr[-300:])
        r = correr("load.py")
        verificar("27. La carga repetida termina bien", r.returncode == 0, r.stderr[-300:])
        repetido = hechos(spark)
        indicadores_repetido = indicador(spark, "a_citas_por_estado.sql")
        verificar(
            "28. Repetir el pipeline deja los mismos hechos",
            repetido == despues,
            f"antes={len(despues)} despues={len(repetido)}",
        )
        verificar(
            "29. Repetir el pipeline deja los mismos indicadores",
            indicadores_repetido == recuperados,
            f"{indicadores_repetido} vs {recuperados}",
        )
        verificar(
            "30. El numero de hechos no crecio al repetir (idempotencia)",
            len(repetido) == len(despues),
            f"{len(despues)} -> {len(repetido)}",
        )
    finally:
        spark.stop()

    if fallos == 0:
        print("\nTodo paso.")
        sys.exit(0)
    print(f"\n{fallos} verificaciones fallaron.")
    sys.exit(1)


if __name__ == "__main__":
    main()
