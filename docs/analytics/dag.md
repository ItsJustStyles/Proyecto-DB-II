# Orquestación en Airflow

El DAG `medicitas_etl_diario` (`analytics/dags/medicitas_etl_dag.py`) encadena las etapas del ETL. Airflow no ejecuta PySpark dentro de su propio contenedor: usa el socket de Docker para lanzar cada comando en el contenedor de trabajo `medicitas_etl_runner`.

## Configuración del DAG

| Propiedad | Valor |
|---|---|
| `dag_id` | `medicitas_etl_diario` |
| Descripción | Extract → Transform → Validate → Load → Audit |
| Horario | `0 2 * * *` (02:00 todos los días) |
| `start_date` | `2026-11-01` |
| `catchup` | `False` |
| `max_active_runs` | `1` |
| Reintentos | `2`, con `retry_delay = 30 s` |
| Etiquetas | `medicitas`, `etl`, `etapa2` |
| Ejecutor | `SequentialExecutor` |

## Tareas y orden

```mermaid
flowchart LR
    P["preparar_reproceso<br/>Bash"] --> E["extract_oltp<br/>Bash / docker exec"]
    E --> T["transform_spark<br/>Bash / docker exec"]
    T --> V["validate_staging<br/>Python"]
    V --> L["load_warehouse<br/>Bash / docker exec"]
    L --> A["registrar_auditoria<br/>Python"]
```

| Tarea | Qué hace | Dónde corre |
|---|---|---|
| `preparar_reproceso` | Si `forzar_reproceso=True`, borra los tres checkpoints; si no, solo informa los parámetros | Airflow |
| `extract_oltp` | `python extract.py` con `--lote-id`, `--fecha-inicio` y `--fecha-fin` según los parámetros; se omite si `solo_reprocesar_lote=True` | `docker exec medicitas_etl_runner` |
| `transform_spark` | `python transform.py` (opcionalmente `--lote-id`) | `docker exec medicitas_etl_runner` |
| `validate_staging` | Verifica el manifiesto, los conteos y la existencia física de los Parquet antes de publicar | Airflow |
| `load_warehouse` | `python load.py` (opcionalmente `--lote-id`) | `docker exec medicitas_etl_runner` |
| `registrar_auditoria` | Escribe el resumen de la corrida en `/datos/logs/` | Airflow |

`validate_staging` rechaza el lote si faltan campos del manifiesto, el estado no es `LISTO_PARA_PUBLICAR`, hay conteos negativos, `validas + cuarentena > leidas`, hay citas leídas pero cero válidas, falta una dimensión o no existen los Parquet de una partición declarada. Es una barrera entre transformar y publicar.

## Parámetros de ejecución

| Parámetro | Tipo | Efecto |
|---|---|---|
| `forzar_reproceso` | booleano | Borra `extraccion.json`, `transformacion.json` y `carga.json` antes de empezar |
| `solo_reprocesar_lote` | booleano | Omite `extract_oltp` y reprocesa transform + validate + load sobre `lote_id` |
| `fecha_inicio` / `fecha_fin` | ISO 8601 o nulo | Lectura selectiva por periodo (no avanza el checkpoint de extracción) |
| `lote_id` | texto o nulo | Lote específico a procesar |

## Bitácora de la corrida

`registrar_auditoria` escribe dos archivos en el volumen `etl_datos`:

- `/datos/logs/ejecuciones_etl.jsonl`: una línea JSON por corrida con `run_id`, `lote_id`, parámetros, métricas (`leidos`, `validos`, `rechazados_cuarentena`, `aplicados_dw`, `particiones_afectadas`), duración total y duración por tarea.
- `/datos/logs/ejecuciones_etl.log`: la misma información en texto legible.

## Cómo ejecutarlo

La interfaz está en <http://localhost:8082> (`admin` / `admin` por defecto en `.env.example`). Para dispararlo por línea de comandos:

```powershell
# Ejecución normal
docker compose exec airflow airflow dags trigger medicitas_etl_diario

# Reproceso completo
docker compose exec airflow airflow dags trigger medicitas_etl_diario \
  --conf '{"forzar_reproceso": true}'

# Solo un lote ya transformado
docker compose exec airflow airflow dags trigger medicitas_etl_diario \
  --conf '{"solo_reprocesar_lote": true, "lote_id": "lote_20261205T120000000000Z"}'
```

También se puede ejecutar el ETL fuera de Airflow con `docker compose exec etl-worker python run_etl.py`, que llama a `extract.main()`, `transform.main()` y `load.main()` en ese orden.

## Requisitos y límites

| Requisito | Consecuencia si falta |
|---|---|
| Socket `/var/run/docker.sock` montado en `airflow` | `docker exec` no puede alcanzar el contenedor de trabajo |
| Contenedor llamado exactamente `medicitas_etl_runner` | Los comandos apuntan a ese nombre fijo; renombrarlo rompe el DAG |
| `etl-worker` levantado | `docker exec` falla aunque Airflow esté sano |
| CLI `docker` dentro de Airflow | El `command` de Compose la descarga al arrancar; sin red, el DAG no la tiene |

`SequentialExecutor` y el socket de Docker son aceptables para evaluación local, no para producción. En producción correspondería un ejecutor de Airflow o Kubernetes con imágenes propias, sin acceso al socket del host.
