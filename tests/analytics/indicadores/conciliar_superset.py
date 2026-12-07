"""Segunda parte de CA6: conciliacion de indicadores entre medicitas_dw y Superset."""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "superset"))
from verificar_superset_seguridad import Cliente  # noqa: E402

DASHBOARD_UUID = "d537c66a-f68f-54ca-bf1f-139853ff6598"
CHART_UUIDS = {
    "citas_por_estado": "490d06d7-05f1-5f2e-9286-6ea039c8d69d",
    "tasa_ausentismo": "017ac6dc-8943-5b32-870e-6d6ca2ae79ba",
    "tasa_cancelacion": "b3a70970-fa67-5280-8833-3027689d502c",
    "anticipacion_promedio": "7daa8f6e-a100-5c72-aa37-e6de96123ed1",
    "ultima_actualizacion": "5f59e5d7-9bcf-5b63-90d1-0c4e76506c30",
}
TOLERANCIA = 1e-6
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


def metrica_sum(col, alias):
    return {
        "expressionType": "SIMPLE",
        "column": {"column_name": col},
        "aggregate": "SUM",
        "label": alias,
    }


def consultar_dw():
    py = """
import json, os
from pyhive import hive

db = os.environ.get("DW_DATABASE", "medicitas_dw")
conn = hive.Connection(host="spark-thrift-server", port=10000, username="spark", database=db)
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM fact_cita WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1")
total_citas = int(cur.fetchone()[0] or 0)

cur.execute("SELECT SUM(es_ausente), SUM(es_atendida + es_ausente) FROM fact_cita WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1")
r_aus = cur.fetchone()
tasa_aus = None if not r_aus[1] else float(r_aus[0]) / float(r_aus[1])

cur.execute("SELECT SUM(es_cancelada), SUM(CASE WHEN estado_codigo IN ('RESERVADA','ATENDIDA','AUSENTE','CANCELADA') THEN 1 ELSE 0 END) FROM fact_cita WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1")
r_can = cur.fetchone()
tasa_can = None if not r_can[1] else float(r_can[0]) / float(r_can[1])

cur.execute("SELECT SUM(CASE WHEN es_reprogramada = 0 THEN anticipacion_horas END), COUNT(CASE WHEN es_reprogramada = 0 THEN anticipacion_horas END) FROM fact_cita WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1")
r_ant = cur.fetchone()
ant_prom = None if not r_ant[1] else float(r_ant[0]) / float(r_ant[1])

cur.execute("SELECT MAX_BY(lote_id, actualizado_en_utc) FROM etl_control_cargas")
ultimo_lote = cur.fetchone()[0]

print("JSON_DW|" + json.dumps({
    "total_citas": total_citas,
    "tasa_ausentismo": tasa_aus,
    "tasa_cancelacion": tasa_can,
    "anticipacion_prom_horas": ant_prom,
    "ultimo_lote": ultimo_lote,
}, default=str))
conn.close()
"""
    res = subprocess.run(
        ["docker", "compose", "exec", "-T", "superset", "/app/.venv/bin/python", "-"],
        input=py,
        capture_output=True,
        text=True,
        check=True,
    )
    for linea in res.stdout.splitlines():
        if linea.startswith("JSON_DW|"):
            return json.loads(linea.split("|", 1)[1])
    raise RuntimeError(f"Sin respuesta de Spark Thrift: {res.stdout} {res.stderr}")


def iguales(a, b):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) < TOLERANCIA


def main():
    plataforma = Cliente()
    plataforma.login("plataforma")

    # s1. Dashboard y 5 charts registrados en Superset
    dash = plataforma.api(f"/dashboard/{DASHBOARD_UUID}")
    charts = {c["uuid"]: c for c in plataforma.api("/chart/?q=(page_size:50)").json()["result"]}
    faltantes = [k for k, u in CHART_UUIDS.items() if u not in charts]
    verificar(
        "s1. Dashboard y los 5 graficos de indicadores existen en Superset",
        dash.status_code == 200 and not faltantes,
        f"status={dash.status_code}, faltantes={faltantes}",
    )
    if faltantes:
        sys.exit(1)

    datasets = {
        d["table_name"]: d["id"]
        for d in plataforma.api("/dataset/?q=(page_size:50)").json()["result"]
    }
    dw = consultar_dw()

    # s2. Citas por estado
    r_a = plataforma.datos_grafico(
        datasets["citas_por_estado"], [metrica_sum("citas", "n")], ["clinica_id"]
    ).json()["result"][0]
    tot_sup = sum(int(f.get("n") or 0) for f in r_a["data"])
    verificar(
        f"s2. Superset 'Citas por estado' concilia con DW ({tot_sup} == {dw['total_citas']})",
        tot_sup == dw["total_citas"] and r_a.get("is_cached") is None,
        f"Superset={tot_sup}, DW={dw['total_citas']}, cached={r_a.get('is_cached')}",
    )

    # s3. Tasa de ausentismo
    r_b = plataforma.datos_grafico(
        datasets["tasa_ausentismo"],
        [metrica_sum("ausentes", "num"), metrica_sum("atendidas_y_ausentes", "den")],
        ["clinica_id"],
    ).json()["result"][0]
    num_b = sum(float(f.get("num") or 0) for f in r_b["data"])
    den_b = sum(float(f.get("den") or 0) for f in r_b["data"])
    tasa_b = None if den_b == 0 else num_b / den_b
    verificar(
        "s3. Superset 'Tasa de ausentismo' concilia con DW sin cache",
        iguales(tasa_b, dw["tasa_ausentismo"]) and r_b.get("is_cached") is None,
        f"Superset={tasa_b}, DW={dw['tasa_ausentismo']}",
    )

    # s4. Tasa de cancelacion
    r_c = plataforma.datos_grafico(
        datasets["tasa_cancelacion"],
        [metrica_sum("canceladas", "num"), metrica_sum("base_sin_reprogramadas", "den")],
        ["clinica_id"],
    ).json()["result"][0]
    num_c = sum(float(f.get("num") or 0) for f in r_c["data"])
    den_c = sum(float(f.get("den") or 0) for f in r_c["data"])
    tasa_c = None if den_c == 0 else num_c / den_c
    verificar(
        "s4. Superset 'Tasa de cancelacion' concilia con DW sin cache",
        iguales(tasa_c, dw["tasa_cancelacion"]) and r_c.get("is_cached") is None,
        f"Superset={tasa_c}, DW={dw['tasa_cancelacion']}",
    )

    # s5. Anticipacion promedio
    r_d = plataforma.datos_grafico(
        datasets["anticipacion_promedio"],
        [metrica_sum("horas_total", "num"), metrica_sum("citas_consideradas", "den")],
        ["clinica_id"],
    ).json()["result"][0]
    num_d = sum(float(f.get("num") or 0) for f in r_d["data"])
    den_d = sum(float(f.get("den") or 0) for f in r_d["data"])
    ant_d = None if den_d == 0 else num_d / den_d
    verificar(
        "s5. Superset 'Anticipacion promedio' concilia con DW sin cache",
        iguales(ant_d, dw["anticipacion_prom_horas"]) and r_d.get("is_cached") is None,
        f"Superset={ant_d}, DW={dw['anticipacion_prom_horas']}",
    )

    # s6. Ultima actualizacion tras ejecucion de carga
    if subprocess.run(["docker", "compose", "ps", "--status", "running", "-q", "etl-worker"], capture_output=True, text=True).stdout.strip():
        subprocess.run(
            ["docker", "compose", "exec", "-T", "etl-worker", "python", "load.py"],
            capture_output=True,
            text=True,
        )
        dw = consultar_dw()

    r_e = plataforma.datos_grafico(
        datasets["ultima_actualizacion"], [], ["clinica_id", "ultimo_lote"]
    ).json()["result"][0]
    lotes_sup = {f.get("ultimo_lote") for f in r_e["data"] if f.get("ultimo_lote")}
    verificar(
        "s6. Superset 'Ultima actualizacion' refleja la carga mas reciente sin cache obsoleta",
        (dw["ultimo_lote"] in lotes_sup or (dw["ultimo_lote"] is None and not lotes_sup))
        and r_e.get("is_cached") is None,
        f"Superset={lotes_sup}, DW={dw['ultimo_lote']}, cached={r_e.get('is_cached')}",
    )

    sys.exit(0 if fallos == 0 else 1)


if __name__ == "__main__":
    main()