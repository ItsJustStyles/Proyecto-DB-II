# Indicadores y dashboard

Los cuatro indicadores de la Etapa 2 (E2-9) se calculan con Spark SQL sobre el esquema estrella y se sirven en un dashboard de Superset; el dashboard añade una quinta visualización con la marca de última carga. Los archivos SQL viven en `analytics/sql/indicadores/` y no llevan calificador de base de datos: el llamador elige `medicitas_dw` o una base de control.

## Indicadores

| # | Indicador | Archivo | Fórmula | Denominador |
|---|---|---|---|---|
| 1 | Citas por estado | [`a_citas_por_estado.sql`](../../analytics/sql/indicadores/a_citas_por_estado.sql) | `COUNT(*)` agrupado por clínica, mes, profesional, servicio y estado | — |
| 2 | Tasa de ausentismo | [`b_tasa_ausentismo.sql`](../../analytics/sql/indicadores/b_tasa_ausentismo.sql) | `SUM(es_ausente) / NULLIF(SUM(es_atendida + es_ausente), 0)` | Citas atendidas + ausentes |
| 3 | Tasa de cancelación | [`c_tasa_cancelacion.sql`](../../analytics/sql/indicadores/c_tasa_cancelacion.sql) | `SUM(es_cancelada) / NULLIF(SUM(CASE WHEN estado IN ('RESERVADA','ATENDIDA','AUSENTE','CANCELADA') THEN 1 ELSE 0 END), 0)` | Citas sin reprogramadas |
| 4 | Anticipación promedio | [`d_anticipacion_promedio.sql`](../../analytics/sql/indicadores/d_anticipacion_promedio.sql) | `AVG(anticipacion_horas)` con `es_reprogramada = 0` | Citas no reprogramadas |
| 5 | Última actualización (frescura, no indicador) | [`e_ultima_actualizacion.sql`](../../analytics/sql/indicadores/e_ultima_actualizacion.sql) | `MAX(actualizado_en_utc)` y `MAX_BY(lote_id, actualizado_en_utc)` por clínica | — |

### Reglas de cálculo

- **`SUM/SUM`, nunca `AVG` de tasas.** Una tasa agregada se calcula sumando numeradores y denominadores y dividiendo al final. Promediar las tasas de cada subgrupo daría el mismo peso a un grupo con 2 citas que a uno con 2 000. Los SQL de indicadores y las métricas derivadas de Superset siguen esa regla: `SUM(ausentes) / NULLIF(SUM(atendidas_y_ausentes), 0)`, `SUM(canceladas) / NULLIF(SUM(base_sin_reprogramadas), 0)` y `SUM(horas_total) / NULLIF(SUM(citas_consideradas), 0)`.
- **`REPROGRAMADA` no es `CANCELADA`.** Se cuenta aparte en el indicador 1 y se excluye de los denominadores de ausentismo y cancelación. Tampoco entra en anticipación.
- **Ausentismo** no usa como denominador el total de citas: una cita `RESERVADA` aún no tiene desenlace, y una `CANCELADA` no es una inasistencia.
- **Cancelación** excluye `REPROGRAMADA` para no contar como cancelación una cita que se movió a otro horario.
- **Anticipación** se mide en horas entre `creada_en` y `inicio`; si la cita se creó después de su inicio, el valor es negativo y se conserva.

### Periodos vacíos y valores nulos

| Situación | Resultado |
|---|---|
| Denominador 0 (p. ej. solo hay `RESERVADA` y `REPROGRAMADA`) | `NULLIF(..., 0)` devuelve `NULL`; no hay error de división |
| Periodo sin ninguna cita | La fila no aparece en el resultado |
| Filtro de Superset sin coincidencias | El gráfico muestra el estado vacío de Superset, no un cero inventado |
| Clínica sin datos | No aparece en los indicadores agrupados; `dim_clinica` la conserva |
| `estado_codigo` desconocido | `transform.py` lo etiqueta `DESCONOCIDO` y no suma a las banderas |

Un `NULL` no es un `0`: en el dashboard se muestra como celda vacía o “sin datos”. El conjunto de control incluye a propósito el periodo `1|2027-01`, que no tiene filas, y la clínica 3 en `2026-11`, cuyo denominador de ausentismo es 0.

## Conjunto de control

`tests/analytics/indicadores/esperados.json` contiene valores calculados **a mano** sobre 15 citas de control, no generados con las consultas que se prueban. Las fracciones se escriben sin simplificar para poder revisarlas.

| Clínica \| periodo | Citas | Ausentismo | Cancelación | Anticipación (h) |
|---|---:|---|---|---|
| `1 \| 2026-11` | 6 (2 ATENDIDA, 1 AUSENTE, 1 CANCELADA, 1 REPROGRAMADA, 1 RESERVADA) | `1/3` = 0.3333 | `1/5` = 0.2000 | `254/5` = 50.80 |
| `1 \| 2026-12` | 3 (3 ATENDIDA) | `0/3` = 0.0000 | `0/3` = 0.0000 | `72/3` = 24.00 |
| `2 \| 2026-11` | 3 (2 AUSENTE, 1 CANCELADA) | `2/2` = 1.0000 | `1/3` = 0.3333 | `68/3` = 22.6667 |
| `3 \| 2026-11` | 2 (1 RESERVADA, 1 REPROGRAMADA) | `NULL` (denominador 0) | `0/1` = 0.0000 | `50/1` = 50.00 |
| `3 \| 2026-12` | 1 (1 REPROGRAMADA) | `NULL` | `NULL` | `NULL` |
| `1 \| 2027-01` | 0 | sin fila | sin fila | sin fila |

Desglose por profesional de la clínica 1 en `2026-11`:

| Profesional | Ausentismo | Cancelación | Anticipación (h) |
|---|---|---|---|
| Dra. Mora | `1/3` = 0.3333 | `0/3` = 0.0000 | `144/3` = 48.00 |
| Dr. Rojas | `NULL` | `1/2` = 0.5000 | `110/2` = 55.00 |

El total del conjunto es 15 citas. La prueba `tests/analytics/test_indicadores.py` ejecuta los `.sql` sobre una base `medicitas_control` aparte y compara contra estos valores; no toca `medicitas_dw`.

## Dashboard de Superset

`infra/superset/assets/` define el dashboard **Indicadores operativos MediCitas** (`slug: indicadores_medicitas`) y sus cinco gráficos. `superset_bootstrap` los importa de forma idempotente.

| Gráfico | Tipo | Métrica | Qué muestra |
|---|---|---|---|
| Citas por estado | Pie | `total_citas` (`SUM(citas)`) | Distribución de citas por estado |
| Tasa de ausentismo | Big number | `tasa_ausentismo_agregada` (`SUM/SUM`) | Porcentaje de ausentes sobre atendidas + ausentes |
| Tasa de cancelación | Big number | `tasa_cancelacion_agregada` (`SUM/SUM`) | Porcentaje de canceladas sin reprogramadas |
| Anticipación promedio | Big number | `anticipacion_promedio_agregada` (`SUM/SUM`) | Horas promedio, sin reprogramadas |
| Última actualización | Tabla | `MAX(actualizado_en_utc)` | Fecha y lote de la última carga |

### Filtros

El dashboard define cuatro filtros nativos, todos de selección múltiple:

| Filtro | Columna | Origen |
|---|---|---|
| Clínica | `clinica` | `citas_por_estado` |
| Periodo | `anio_mes` | `citas_por_estado` |
| Profesional | `profesional` | `citas_por_estado` |
| Servicio | `servicio` | `citas_por_estado` |

Los gráficos usan datasets derivados de los `.sql` de indicadores, no las tablas crudas del catálogo. El filtro de clínica se combina con la regla RLS del usuario: un usuario de clínica 1 no puede ampliar el alcance cambiando el filtro.

### Actualización y caché

| Aspecto | Comportamiento |
|---|---|
| Caché de Superset | Deshabilitada (`NullCache`); cada consulta va al warehouse |
| `cache_timeout` de los assets | `null` |
| Frecuencia de refresco del dashboard | `0` (sin refresco automático) |
| Actualización de datos | Solo cuando termina una publicación del ETL |
| Mientras se publica | El gate `etl_estado_publicacion` devuelve cero filas (consultas deshabilitadas) |
| Tras una publicación | El siguiente *refresh* del navegador ve los datos nuevos, sin esperar TTL |

El gráfico de última actualización permite distinguir “no hay datos para el filtro” de “el ETL no ha corrido”. No hay caché que ocultar una carga reciente ni que sirva un resultado viejo.
