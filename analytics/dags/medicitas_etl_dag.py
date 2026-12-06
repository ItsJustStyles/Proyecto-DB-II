from datetime import datetime, timedelta, timezone
import glob
import json
import os

from airflow import DAG
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator

DATOS_DIR = "/datos"
CRUDOS_DIR = os.path.join(DATOS_DIR, "crudos")
STAGING_DIR = os.path.join(DATOS_DIR, "staging")
WAREHOUSE_DIR = os.path.join(DATOS_DIR, "warehouse")
LOGS_DIR = os.path.join(DATOS_DIR, "logs")

TRANSFORM_CP_PATH = os.path.join(DATOS_DIR, "checkpoint", "transformacion.json")
LOAD_CP_PATH = os.path.join(DATOS_DIR, "checkpoint", "carga.json")

default_args = {
    "owner": "medicitas",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(seconds=30),
}


def _resolver_lote_objetivo(lote_param: str = "") -> str:
    if lote_param and str(lote_param).strip() and str(lote_param).strip() != "None":
            return str(lote_param).strip()

    if os.path.exists(TRANSFORM_CP_PATH):
        with open(TRANSFORM_CP_PATH, encoding="utf-8") as f:
            info = json.load(f)
        lote = info.get("ultimo_lote_id")
        if lote:
            return str(lote)

    lotes = sorted(
        os.path.basename(p)
        for p in glob.glob(os.path.join(STAGING_DIR, "lote_*"))
        if os.path.isdir(p) and not p.endswith(".tmp")
    )
    if lotes:
        return lotes[-1]

    raise FileNotFoundError("No se encontró ningún lote en transformacion.json ni en /datos/staging.")


def validar_staging(**context):
    params = context.get("params", {})
    lote = _resolver_lote_objetivo(params.get("lote_id", ""))
    lote_dir = os.path.join(STAGING_DIR, lote)
    manifiesto_path = os.path.join(lote_dir, "manifiesto_transform.json")

    if not os.path.exists(manifiesto_path):
        raise FileNotFoundError(
            f"Validación fallida: no existe {manifiesto_path} para el lote {lote}."
        )

    with open(manifiesto_path, encoding="utf-8") as f:
        manifiesto = json.load(f)

    # 1. Validar esquema de manifiesto_transform.json generado por transform.py
    campos_requeridos = [
        "lote_id",
        "estado",
        "leidas",
        "validas_unicas",
        "rechazadas_cuarentena",
        "particiones_afectadas",
        "dimensiones",
    ]
    faltantes = [c for c in campos_requeridos if c not in manifiesto]
    if faltantes:
        raise ValueError(f"Esquema inválido en {manifiesto_path}, faltan campos: {faltantes}")

    if manifiesto.get("estado") != "LISTO_PARA_PUBLICAR":
        raise ValueError(f"Estado inesperado en {manifiesto_path}: {manifiesto.get('estado')}")

    leidas = int(manifiesto["leidas"])
    validas = int(manifiesto["validas_unicas"])
    cuarentena = int(manifiesto["rechazadas_cuarentena"])
    particiones = manifiesto["particiones_afectadas"]
    dimensiones = manifiesto["dimensiones"]

    # 2. Validar conteos y calidad antes de publicar al DW
    if leidas < 0 or validas < 0 or cuarentena < 0:
        raise ValueError(f"Conteos negativos en manifiesto: {manifiesto}")

    if validas + cuarentena > leidas:
        raise ValueError(
            f"Conteos inconsistentes en lote {lote}: validas ({validas}) + cuarentena ({cuarentena}) > leidas ({leidas})"
        )

    if leidas > 0 and validas == 0:
        raise ValueError(
            f"Calidad rechazada en lote {lote}: 0 registros válidos de {leidas} leídos ({cuarentena} en cuarentena)."
        )

    # 3. Validar dimensiones y archivos Parquet físicos en staging
    dims_esperadas = ["dim_clinica", "dim_profesional", "dim_servicio", "dim_fecha"]
    for dim in dims_esperadas:
        if dim not in dimensiones:
            raise ValueError(f"Falta dimensión '{dim}' en el manifiesto del lote {lote}.")
        parquets_dim = glob.glob(os.path.join(lote_dir, dim, "*.parquet"))
        if int(dimensiones[dim]) > 0 and not parquets_dim:
            raise FileNotFoundError(f"No existen archivos Parquet físicos para {dim} en {lote_dir}.")

    for part in particiones:
        parquets_part = glob.glob(os.path.join(lote_dir, "fact_cita", f"anio_mes={part}", "*.parquet"))
        if not parquets_part:
            raise FileNotFoundError(
                f"Falta partición Parquet fact_cita/anio_mes={part} en {lote_dir}."
            )

    context["ti"].xcom_push(key="lote_validado", value=lote)
    print(
        f"[VALIDACION STAGING OK] lote={lote} | leidas={leidas} | validas={validas} | "
        f"cuarentena={cuarentena} | particiones={particiones}"
    )


def registrar_auditoria_corrida(**context):
    os.makedirs(LOGS_DIR, exist_ok=True)
    ti = context["ti"]
    dag_run = context["dag_run"]
    params = context.get("params", {})

    lote = ti.xcom_pull(task_ids="validate_staging", key="lote_validado") or _resolver_lote_objetivo(
        params.get("lote_id", "")
    )

    m_extract = {}
    ruta_m_ext = os.path.join(CRUDOS_DIR, lote, "manifiesto.json")
    if os.path.exists(ruta_m_ext):
        with open(ruta_m_ext, encoding="utf-8") as f:
            m_extract = json.load(f)

    m_transform = {}
    ruta_m_tr = os.path.join(STAGING_DIR, lote, "manifiesto_transform.json")
    if os.path.exists(ruta_m_tr):
        with open(ruta_m_tr, encoding="utf-8") as f:
            m_transform = json.load(f)

    m_load = {}
    if os.path.exists(LOAD_CP_PATH):
        with open(LOAD_CP_PATH, encoding="utf-8") as f:
            m_load = json.load(f)

    inicio = dag_run.start_date
    fin = datetime.now(timezone.utc)
    duracion_total = round((fin - inicio).total_seconds(), 2) if inicio else None

    tiempos_tareas = {}
    for task_inst in dag_run.get_task_instances():
        if task_inst.duration is not None:
            tiempos_tareas[task_inst.task_id] = round(float(task_inst.duration), 2)

    leidos = m_transform.get("leidas", m_extract.get("cantidades", {}).get("cita", 0))
    validos = m_transform.get("validas_unicas", 0)
    rechazados = m_transform.get("rechazadas_cuarentena", 0)
    aplicados = validos if m_load.get("ultimo_lote_id") == lote else 0

    registro = {
        "timestamp_utc": fin.isoformat(),
        "dag_id": dag_run.dag_id,
        "run_id": dag_run.run_id,
        "lote_id": lote,
        "parametros": {
            "forzar_reproceso": params.get("forzar_reproceso", False),
            "solo_reprocesar_lote": params.get("solo_reprocesar_lote", False),
            "fecha_inicio": params.get("fecha_inicio", ""),
            "fecha_fin": params.get("fecha_fin", ""),
            "lote_id": params.get("lote_id", ""),
        },
        "metricas": {
            "leidos": leidos,
            "validos": validos,
            "rechazados_cuarentena": rechazados,
            "aplicados_dw": aplicados,
            "particiones_afectadas": m_transform.get("particiones_afectadas", []),
        },
        "duracion_total_segundos": duracion_total,
        "duracion_por_tarea_segundos": tiempos_tareas,
        "estado": "SUCCESS",
    }

    # 1. Bitácora estructurada JSONL (una línea JSON por corrida)
    jsonl_path = os.path.join(LOGS_DIR, "ejecuciones_etl.jsonl")
    with open(jsonl_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        f.flush()

    # 2. Bitácora legible en texto plano
    log_path = os.path.join(LOGS_DIR, "ejecuciones_etl.log")
    resumen = (
        f"[{registro['timestamp_utc']}] run_id={dag_run.run_id} | lote={lote} | "
        f"leidos={leidos} | validos={validos} | rechazados={rechazados} | "
        f"aplicados={aplicados} | duracion_total={duracion_total}s | tareas={tiempos_tareas}"
    )
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(resumen + "\n")
        f.flush()

    print(f"[BITACORA ETL] {resumen}")


with DAG(
    dag_id="medicitas_etl_diario",
    description="Orquestación ETL incremental de MediCitas (Extract -> Transform -> Validate -> Load -> Audit)",
    default_args=default_args,
    schedule="0 2 * * *",
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,
    params={
        "forzar_reproceso": Param(
            False,
            type="boolean",
            description="Reinicia checkpoints de extracción, transformación y carga para reproceso completo",
        ),
        "solo_reprocesar_lote": Param(
            False,
            type="boolean",
            description="Omite extract.py y reprocesa únicamente transform + validate + load sobre lote_id",
        ),
        "fecha_inicio": Param(
            None,
            type=["null", "string"],
            description="Fecha/hora inicio opcional (ISO-8601, ej. 2026-11-01 o 2026-11-01T00:00:00Z)",
        ),
        "fecha_fin": Param(
            None,
            type=["null", "string"],
            description="Fecha/hora fin opcional (ISO-8601, ej. 2026-11-30 o 2026-11-30T23:59:59Z)",
        ),
        "lote_id": Param(
            None,
            type=["null", "string"],
            description="Identificador de lote específico opcional (ej. lote_20261205T120000000000Z)",
        ),
    },
    tags=["medicitas", "etl", "etapa2"],
) as dag:

    preparar_reproceso = BashOperator(
        task_id="preparar_reproceso",
        bash_command="""
        if [ "{{ params.forzar_reproceso }}" = "True" ]; then
            echo "Reiniciando checkpoints por reproceso completo..."
            rm -f /datos/checkpoint/extraccion.json /datos/checkpoint/transformacion.json /datos/checkpoint/carga.json
        else
            echo "Ejecución normal (fecha_inicio='{{ params.fecha_inicio }}', fecha_fin='{{ params.fecha_fin }}', lote_id='{{ params.lote_id }}')."
        fi
        """,
    )

    extraer = BashOperator(
        task_id="extract_oltp",
        bash_command="""
        if [ "{{ params.solo_reprocesar_lote }}" = "True" ]; then
            echo "Omitiendo extracción: solo_reprocesar_lote=True para lote '{{ params.lote_id or '' }}'."
            exit 0
        fi
        CMD="python extract.py"
        if [ -n "{{ params.lote_id or '' }}" ]; then
            CMD="$CMD --lote-id '{{ params.lote_id }}'"
        fi
        if [ -n "{{ params.fecha_inicio or '' }}" ]; then
            CMD="$CMD --fecha-inicio '{{ params.fecha_inicio }}'"
        fi
        if [ -n "{{ params.fecha_fin or '' }}" ]; then
            CMD="$CMD --fecha-fin '{{ params.fecha_fin }}'"
        fi
        docker exec medicitas_etl_runner sh -c "$CMD"
        """,
    )

    transformar = BashOperator(
        task_id="transform_spark",
        bash_command="""
        CMD="python transform.py"
        if [ -n "{{ params.lote_id or '' }}" ]; then
            CMD="$CMD --lote-id '{{ params.lote_id }}'"
        fi
        docker exec medicitas_etl_runner sh -c "$CMD"
        """,
    )

    validar = PythonOperator(
        task_id="validate_staging",
        python_callable=validar_staging,
    )

    cargar = BashOperator(
        task_id="load_warehouse",
        bash_command="""
        CMD="python load.py"
        if [ -n "{{ params.lote_id or '' }}" ]; then
            CMD="$CMD --lote-id '{{ params.lote_id }}'"
        fi
        docker exec medicitas_etl_runner sh -c "$CMD"
        """,
    )
    auditar = PythonOperator(
        task_id="registrar_auditoria",
        python_callable=registrar_auditoria_corrida,
    )

    preparar_reproceso >> extraer >> transformar >> validar >> cargar >> auditar