# Prueba de instalación limpia y persistencia (E2-7, E2-11, CA1)

Ejecutar desde la raíz del proyecto, en PowerShell.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `docker-compose.yml` | Define los servicios, volúmenes persistentes (`metastore_dbdata`, `etl_datos`, `superset_dbdata`) y jobs de inicialización. |
| `infra/superset/bootstrap.py` | Importa de forma idempotente la conexión, los 5 datasets, los 5 gráficos, el dashboard, los roles y las reglas RLS. |
| `tests/analytics/test_ca1_instalacion.ps1` | Verifica salud de servicios, DAG en Airflow, consulta SQL al warehouse real (`medicitas_dw`) y persistencia tras reiniciar Metastore y Spark Thrift Server. |
| `tests/superset/test_superset_seguridad.ps1` | Complementa CA1 reiniciando el contenedor `superset` y verificando que los dashboards y gráficos siguen accesibles. |

## 1. Levantar y correr la prueba

```powershell
docker compose up --build -d
powershell -ExecutionPolicy Bypass -File tests\analytics\test_ca1_instalacion.ps1
```

La prueba consulta `medicitas_dw` mediante Spark Thrift Server (`pyhive`), reinicia de forma escalonada `hive_metastore` y `spark-thrift-server`, y verifica que una sesión nueva conserva las tablas registradas y sus conteos exactos sin vistas temporales ni pérdida de datos.

## Resultado esperado

Cinco líneas `[PASA]` y al final `Todo paso.`

| Prueba | Verifica |
|---|---|
| 1 | `hive_metastore`, `spark-thrift-server` y `superset` están levantados y en estado `healthy` |
| 2 | El DAG de Airflow está cargado y disponible sin editar código |
| 3 | Las tablas de `medicitas_dw` (`dim_clinica`, `dim_profesional`, `dim_servicio`, `fact_cita`) son consultables por nombre |
| 4 | `hive_metastore` y `spark-thrift-server` regresan a estado `healthy` tras reiniciarse |
| 5 | Una sesión nueva de Spark SQL consulta las mismas tablas y obtiene exactamente los mismos conteos tras el reinicio |

## 2. Verificar persistencia de Superset tras reinicio

Para completar la comprobación de CA1 sobre la capa visual (que Superset conserva su configuración, datasets y dashboard tras reiniciar el servicio):

```powershell
powershell -ExecutionPolicy Bypass -File tests\superset\test_superset_seguridad.ps1
```

## Si falla

| Síntoma | Causa probable |
|---|---|
| `<servicio> no esta arriba` | Falta levantar el stack con `docker compose up --build -d` o algún job inicial (`warehouse_init`, `superset_bootstrap`) aún está terminando. |
| `Faltan tablas en medicitas_dw` | `warehouse_init` falló al crear el catálogo; revisar `docker compose logs warehouse_init`. |
| Error de conexión en puerto `10000` | `spark-thrift-server` aún está inicializando su JVM; esperar a que `docker compose ps` lo marque `(healthy)`. |
| Conteos distintos antes y después del reinicio | El volumen `metastore_dbdata` o `etl_datos` no está montado correctamente en `hive_metastore` y `spark-thrift-server`. |