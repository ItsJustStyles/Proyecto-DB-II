# Prueba de Rendimiento y Optimización Spark (E2-12)

Ejecutar desde la raíz del proyecto, en PowerShell.

## 1. Levantar

```powershell
docker compose up --build -d metastore_db hive_metastore etl-worker
```
El primer arranque de `hive_metastore` puede tardar uno o dos minutos mientras crea el esquema de Hive en PostgreSQL. Se levantan únicamente estos tres servicios para mantener constantes las condiciones de CPU y memoria durante las mediciones.

## 2. Correr el test

```powershell
powershell -ExecutionPolicy Bypass -File tests\analytics\test_rendimiento.ps1
```

Por defecto genera `220000` citas sintéticas con semilla `42` y ejecuta `5` repeticiones por variante. Si deseas ajustar estos parámetros sin editar el script:

```powershell
powershell -ExecutionPolicy Bypass -File tests\analytics\test_rendimiento.ps1 -Citas 250000 -Semilla 42 -Repeticiones 5
```

El test crea una base aislada llamada `medicitas_perf` en `/datos/warehouse_perf`. No toca los datos ni las tablas de `medicitas_dw`.

## Resultado esperado

El script imprime el avance de la generación, el calentamiento (*warm-up*) de la JVM, los tiempos por repetición de cada variante y al final muestra `Listo. Evidencias guardadas en ...\Evidencias`.

| Paso | Verifica |
|---|---|
| 1 | Se generan `220,000` citas sintéticas en `medicitas_perf` (`3` clínicas, `24` profesionales, `12` servicios, `12` particiones `anio_mes`) |
| 2 | Se ejecuta 1 corrida previa de calentamiento (*warm-up*) de JVM y Hive Metastore excluida del promedio |
| 3 | Se ejecutan al menos `3` repeticiones (por defecto `5`) limpiando caché entre corridas para la **Variante A** (sin poda de particiones ni proyección, con `SortMergeJoin`) |
| 4 | Se ejecutan al menos `3` repeticiones (por defecto `5`) limpiando caché entre corridas para la **Variante B** (con *Partition Pruning* en `anio_mes`, *Column Pruning* y `BroadcastHashJoin`) |
| 5 | Se valida mediante `assert` que ambas variantes devuelvan exactamente los mismos resultados fila por fila |
| 6 | Se exportan a `docs/evidence/` los tres archivos de respaldo: `e2_12_mediciones_crudas.csv`, `e2_12_resumen.json` y `e2_12_planes_ejecucion.txt` |

## Si falla

| Paso / Error | Causa probable | Qué revisar |
|---|---|---|
| 1 (Contenedor no encontrado) | `etl-worker` (`medicitas_etl_runner`) no está corriendo | Ejecutar `docker compose ps` y levantar `etl-worker` |
| 1 (`FIELD_STRUCT_LENGTH_MISMATCH`) | Versión desactualizada de `generar_datos.py` | Verificar que `analytics/etl/perf/generar_datos.py` incluya `clinica_sk` en la tupla de hechos |
| 2–4 (Error de conexión Hive) | `hive_metastore` aún iniciando o sin conexión | `docker compose logs hive_metastore --tail 60` |
| 5 (`AssertionError: resultados distintos`) | Los predicados lógicos entre Variante A y B no son equivalentes | Revisar que ambas variantes filtren los mismos periodos `anio_mes` y `clinica_id` |
| 6 (Error al escribir en `docs/evidence/`) | Bloqueo de sincronización de OneDrive sobre la carpeta | Confirmar que `tests\analytics\test_rendimiento.ps1` escriba primero en `$env:TEMP` y luego mueva con `Move-Item` |