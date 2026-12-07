# Prueba de rendimiento y optimización Spark (E2-12)

Informe de la comparación entre una consulta Spark SQL inicial y su versión optimizada sobre el warehouse. El objetivo no es que la variante nueva sea más rápida, sino que lo sea **sin cambiar el resultado**.

## 1. Objetivo y pregunta

¿Cuánto se reduce el tiempo de una consulta analítica representativa —tres meses, una clínica, dos joins y una agregación— al sustituir los *joins* con *shuffle* por *broadcast joins* sobre dimensiones pequeñas y al escribir el predicado de partición de forma directa?

La consulta no es uno de los cuatro indicadores del dashboard, pero tiene su forma: filtra por clínica y periodo, une `fact_cita` con `dim_clinica` y `dim_profesional`, y agrupa por especialidad y estado. Lo que se mide es el tiempo de ejecución de `df.collect()`, no el de planificación.

## 2. Cuello de botella y planes

El plan físico de la variante inicial muestra dos `SortMergeJoin`: cada join ordena y reparte ambas entradas por la clave (`Exchange hashpartitioning` + `Sort`). Las dimensiones tienen pocas filas, así que ese *shuffle* es trabajo evitable. La variante optimizada cambia ambos por `BroadcastHashJoin` con la dimensión como lado derecho.

Ambos planes conservan el filtro de partición y leen solo las columnas necesarias. El plan de la variante A muestra `PartitionFilters: [concat(substring(anio_mes, 1, 7), ) IN (2026-01, 2026-02, 2026-03)]` y `InMemoryFileIndex(3 paths)`, de modo que Spark también reduce las particiones en la variante inicial. Por eso **la mejora no se atribuye a la poda de particiones**: la diferencia observable entre los planes es el tipo de join. Los planes completos están en `docs/evidence/e2_12_planes_ejecucion.txt`.

## 3. Variantes comparadas

| Aspecto | Variante A (inicial) | Variante B (optimizada) |
|---|---|---|
| Join | `SortMergeJoin` (broadcast desactivado) | `BroadcastHashJoin` sobre dimensiones |
| Proyección | Subconsulta `SELECT *` de `fact_cita` | Columnas necesarias desde el inicio |
| Predicado de partición | `CONCAT(SUBSTRING(anio_mes, 1, 7), '') IN (...)` | `anio_mes IN (...)` |
| `spark.sql.autoBroadcastJoinThreshold` | `-1` | `10 MB` |
| Periodo | `2026-01` a `2026-03` | `2026-01` a `2026-03` |
| Clínica | `1` | `1` |
| Resultado esperado | 15 filas | 15 filas, idénticas |

## 4. Condiciones del experimento

| Elemento | Valor |
|---|---|
| Fecha de la medición | `2026-12-06T19:03:46Z` |
| Base de datos | `medicitas_perf` (aislada de `medicitas_dw`) |
| Volumen | 220 000 citas |
| Clínicas / profesionales / servicios | 3 / 24 / 12 |
| Particiones de `fact_cita` | 12 (`2026-01` a `2026-12`) |
| Semilla del generador | `42` |
| Repeticiones por variante | 5 |
| Servicios levantados | `metastore_db`, `hive_metastore`, `etl-worker` |
| Spark | `local[2]`, `spark.sql.shuffle.partitions = 8`, `spark.ui.enabled = false` |
| CPU y memoria del equipo | `[COMPLETAR: CPU y RAM del equipo de medición]` |
| Sistema operativo y versión de Docker | `[COMPLETAR: SO y versión de Docker del equipo de medición]` |

Solo se levantaron los servicios del warehouse para no competir por CPU y memoria con la API, Redis, Airflow o Superset. Aun así, el equipo no estaba aislado: el sistema operativo, el antivirus y otros procesos del host pueden influir en la varianza.

## 5. Metodología

1. `generar_datos.py` recrea `medicitas_perf` y `/datos/warehouse_perf` con 220 000 citas y 12 particiones. No toca `medicitas_dw`.
2. Se ejecuta una corrida de calentamiento (*warm-up*) de la variante A para cargar la JVM, el catálogo Hive y las rutas Parquet. Se registra pero **no entra** en las estadísticas.
3. Para cada una de las 5 repeticiones: se limpia la caché de Spark (`spark.catalog.clearCache()`), se ejecuta A, se limpia de nuevo y se ejecuta B. El orden A → B se mantiene en todas las repeticiones.
4. Cada variante se compara contra su propia primera corrida y se verifica que A y B devuelvan exactamente las mismas 15 filas (`assert res_a_ref == res_b_ref`).
5. Al final se exportan `e2_12_mediciones_crudas.csv`, `e2_12_resumen.json` y `e2_12_planes_ejecucion.txt`.

El calentamiento mide `2190.66 ms`: es la referencia de lo que cuesta la primera consulta con la JVM fría. Excluirlo evita atribuir a la optimización una mejora que solo es arranque.

## 6. Resultados

### 6.1 Tiempos por repetición

| Repetición | A (ms) | B (ms) |
|---:|---:|---:|
| 1 | 626.42 | 691.60 |
| 2 | 489.88 | 389.50 |
| 3 | 452.45 | 336.02 |
| 4 | 462.37 | 304.00 |
| 5 | 440.58 | 262.67 |

### 6.2 Estadísticas

| Estadístico | A (ms) | B (ms) |
|---|---:|---:|
| Media | 494.34 | 396.76 |
| Mediana | 462.37 | 336.02 |
| Desviación estándar | 76.04 | 171.21 |
| Mínimo | 440.58 | 262.67 |
| Máximo | 626.42 | 691.60 |
| Reducción de la media | — | **19.74 %** |
| Reducción de la mediana | — | **27.30 %** |

### 6.3 Equivalencia de resultados

Ambas variantes devolvieron **15 filas idénticas**, comparadas fila por fila en el propio script. Extracto de la salida (clínica 1, un estado por especialidad):

| Especialidad | Estado | Total | Atendidas | Ausentes | Canceladas | Anticipación prom. (h) |
|---|---|---:|---:|---:|---:|---:|
| Especialidad 1 | ATENDIDA | 2 060 | 2 060 | 0 | 0 | 119.57 |
| Especialidad 1 | AUSENTE | 461 | 0 | 461 | 0 | 123.62 |
| Especialidad 1 | CANCELADA | 392 | 0 | 0 | 392 | 121.63 |
| Especialidad 1 | REPROGRAMADA | 94 | 0 | 0 | 0 | 0.00 |
| Especialidad 1 | RESERVADA | 1 586 | 0 | 0 | 0 | 122.05 |

El resultado completo, con las tres especialidades y los cinco estados, está en `docs/evidence/e2_12_resumen.json`.

## 7. Interpretación honesta

- **La media mejora 19.74 %, pero la mediana mejora 27.30 %.** La media de B está inflada por su primera corrida (`691.60 ms`), muy por encima de las otras cuatro. La mediana y el mínimo describen mejor el comportamiento típico de la variante optimizada.
- **La dispersión de B es mayor que la de A** (`171.21 ms` frente a `76.04 ms`). No es que B sea más inestable por diseño: su primera medición cayó en un momento de contención y arrastra la desviación. Con 5 repeticiones no se puede separar el efecto de la optimización del ruido del host.
- **El mínimo de B (262.67 ms) es un 40 % menor que el mínimo de A (440.58 ms)**, y el máximo de B (691.60 ms) es mayor que el de A (626.42 ms). La comparación por mínimos y medianas es más favorable y más estable que por medias.
- **La caché de Spark se limpia entre corridas, pero no la caché de páginas del sistema operativo ni la del catálogo Hive.** Ambas variantes se benefician de esas cachés externas, así que la comparación sigue siendo válida, pero el tiempo absoluto no representa una consulta con el almacenamiento en frío.
- **El orden A → B puede favorecer ligeramente a B**, porque corre después dentro de cada repetición y encuentra el sistema más caliente. Es una limitación del diseño; alternar el orden o aleatorizarlo reduciría ese sesgo.
- **El plan de A ya aplica el filtro de partición.** La mejora observable se atribuye al `BroadcastHashJoin`; la poda y la proyección temprana no se pueden aislar con este experimento. Para atribuirles una parte habría que medir variantes separadas.

## 8. Validez y límites

| Aspecto | Situación |
|---|---|
| Datos | Sintéticos, 220 000 citas, 3 clínicas; no representan la distribución real de una clínica |
| Hardware | Una sola máquina; no se midió CPU ni RAM (`[COMPLETAR]`) |
| Repeticiones | 5 por variante (el mínimo exigido es 3); suficiente para una señal, no para un intervalo de confianza |
| Calentamiento | Una sola corrida de warm-up; la JVM y el catálogo quedan calientes para todas las repeticiones |
| Caché | Se limpia la caché de Spark; no la del sistema operativo ni la del metastore |
| Orden | Siempre A y luego B; posible sesgo a favor de B |
| Aislamiento | Solo los servicios del warehouse, pero el host no está aislado |
| Resultado | Idéntico entre variantes, verificado fila por fila |
| Alcance | Una consulta; no es una prueba de carga de la plataforma |

La conclusión defendible es acotada: **en este equipo, con estos datos y esta consulta, el broadcast join redujo la mediana de 462.37 ms a 336.02 ms sin cambiar el resultado**. No se afirma una mejora universal ni un porcentaje exacto reproducible al milisegundo.

## 9. Reproducción

```powershell
docker compose up --build -d metastore_db hive_metastore etl-worker
python scripts/medir_rendimiento.py
```

Para ajustar volumen, semilla y repeticiones:

```powershell
python scripts/medir_rendimiento.py --citas 250000 --semilla 42 --repeticiones 5
```

El script escribe las evidencias en `docs/evidence/`. Si OneDrive bloquea la carpeta, usar `--salida-docs` con una ruta fuera de OneDrive.

## 10. Si falla

| Paso / Error | Causa probable | Qué revisar |
|---|---|---|
| 1 (Contenedor no encontrado) | `etl-worker` (`medicitas_etl_runner`) no está corriendo | Ejecutar `docker compose ps` y levantar `etl-worker` |
| 1 (`FIELD_STRUCT_LENGTH_MISMATCH`) | Versión desactualizada de `generar_datos.py` | Verificar que `analytics/etl/perf/generar_datos.py` incluya `clinica_sk` en la tupla de hechos |
| 2–4 (Error de conexión Hive) | `hive_metastore` aún iniciando o sin conexión | `docker compose logs hive_metastore --tail 60` |
| 5 (`AssertionError: resultados distintos`) | Los predicados lógicos entre Variante A y B no son equivalentes | Revisar que ambas variantes filtren los mismos periodos `anio_mes` y `clinica_id` |
| 6 (Error al escribir en `docs/evidence/`) | Bloqueo de sincronización de OneDrive sobre la carpeta | Ejecutar con `--salida-docs` apuntando a una carpeta fuera de OneDrive; el script exporta los tres archivos con `docker cp` al terminar |
