from datetime import datetime, timedelta
from airflow import DAG
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
import json
import os

DATOS_DIR = "/datos"

default_args = {
    "owner": "medicitas",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(seconds=30),
}


def validar_staging(**context):
    cp_path = os.path.join(DATOS_DIR, "checkpoint", "transformacion.json")
    if not os.path.exists(cp_path):
        raise FileNotFoundError("No existe checkpoint de transformación.")

    with open(cp_path, "r", encoding="utf-8") as f:
        info = json.load(f)

    lote = info.get("ultimo_lote") or info.get("lote_id") or info.get("lote")
    if not lote:
        staging_dir = os.path.join(DATOS_DIR, "staging")
        lotes = sorted(os.listdir(staging_dir)) if os.path.exists(staging_dir) else []
        lote = lotes[-1] if lotes else None

    if not lote:
        raise ValueError(f"No se encontró identificador de lote en {cp_path}: {info}")

    staging_meta = os.path.join(DATOS_DIR, "staging", lote, "meta.json")
    if os.path.exists(staging_meta):
        with open(staging_meta, "r", encoding="utf-8") as f:
            meta = json.load(f)
        print(
            f"[METRICAS LOTE {lote}] leidas={meta.get('leidas')}, "
            f"validas={meta.get('validas')}, cuarentena={meta.get('cuarentena')}, "
            f"particiones={meta.get('particiones')}"
        )
    else:
        print(f"[VALIDACION] Lote {lote} verificado en staging: {info}")


with DAG(
    dag_id="medicitas_etl_diario",
    description="Orquestación ETL incremental de MediCitas (Extract -> Transform -> Validate -> Load)",
    default_args=default_args,
    schedule="0 2 * * *",  # Todos los días a las 2:00 AM (y ejecutable manual)
    start_date=datetime(2026, 11, 1),
    catchup=False,
    max_active_runs=1,  # Evita corridas simultáneas sobre el mismo warehouse
    params={
        "forzar_reproceso": Param(False, type="boolean", description="Reinicia checkpoint de extracción a 0"),
    },
    tags=["medicitas", "etl", "etapa2"],
) as dag:

    preparar_reproceso = BashOperator(
        task_id="preparar_reproceso",
        bash_command="""
        if [ "{{ params.forzar_reproceso }}" = "True" ]; then
            echo "Reiniciando checkpoint de extracción por reproceso forzado..."
            rm -f /datos/checkpoint/extraccion.json
        else
            echo "Ejecución incremental normal."
        fi
        """,
    )

    extraer = BashOperator(
        task_id="extract_oltp",
        bash_command="docker exec medicitas_etl_runner python extract.py",
    )

    transformar = BashOperator(
        task_id="transform_spark",
        bash_command="docker exec medicitas_etl_runner python transform.py",
    )

    validar = PythonOperator(
        task_id="validate_staging",
        python_callable=validar_staging,
    )

    cargar = BashOperator(
        task_id="load_warehouse",
        bash_command="docker exec medicitas_etl_runner python load.py",
    )

    preparar_reproceso >> extraer >> transformar >> validar >> cargar