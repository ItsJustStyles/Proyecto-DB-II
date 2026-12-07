# Modelo del warehouse

El warehouse es un **esquema estrella** en Parquet, catalogado en Hive Metastore como base `medicitas_dw`. Las tablas son *external*: el catálogo guarda metadatos y ubicaciones, pero los datos viven en el volumen `etl_datos`, bajo `/datos/warehouse`.

## Esquema estrella

```mermaid
erDiagram
    dim_clinica ||--o{ fact_cita : "clinica_sk"
    dim_profesional ||--o{ fact_cita : "profesional_sk"
    dim_servicio ||--o{ fact_cita : "servicio_sk"
    dim_fecha ||--o{ fact_cita : "fecha_inicio_sk"
    dim_fecha ||--o{ fact_cita : "fecha_creacion_sk"

    dim_clinica {
        bigint clinica_id
        string nombre
        string zona_horaria
        boolean activa
        bigint clinica_sk
    }
    dim_profesional {
        bigint clinica_id
        bigint profesional_id
        string nombre_profesional
        int especialidad_id
        string especialidad
        boolean activo
        bigint profesional_sk
    }
    dim_servicio {
        bigint clinica_id
        bigint servicio_id
        string nombre_servicio
        int especialidad_id
        string especialidad
        int duracion_min
        boolean activo
        bigint servicio_sk
    }
    dim_fecha {
        int fecha_sk
        date fecha
        int anio
        int trimestre
        int mes
        string anio_mes
        int dia
        int dia_semana
        boolean es_fin_de_semana
    }
    fact_cita {
        bigint cita_id
        bigint clinica_id
        bigint clinica_sk
        bigint profesional_sk
        bigint servicio_sk
        int estado_id
        string estado_codigo
        bigint cita_origen_id
        timestamp inicio_utc
        timestamp fin_utc
        timestamp creada_en_utc
        timestamp actualizada_en_utc
        date fecha_inicio_local
        date fecha_creacion_local
        int fecha_inicio_sk
        int fecha_creacion_sk
        int duracion_min
        double anticipacion_horas
        int es_atendida
        int es_ausente
        int es_cancelada
        int es_reprogramada
        int version
        bigint cambio_seq
        string lote_id
        timestamp procesado_en
        string anio_mes
    }
```

## Grano de `fact_cita`

Una fila por **cita vigente en el warehouse**, identificada por `(clinica_id, cita_id)`. No es un histórico de versiones: si una cita cambió tres veces, el warehouse conserva solo la versión más reciente (`version` y `cambio_seq` más altos). La reprogramación se representa con dos filas: la original en estado `REPROGRAMADA`, con `cita_origen_id = NULL`, y la nueva con `cita_origen_id` apuntando a la original.

Consecuencia: no se puede reconstruir la evolución de una cita a lo largo del tiempo con este modelo; solo su estado actual. La bitácora del OLTP es la fuente para eso.

## Diccionario de `fact_cita`

| Columna | Tipo | Nulo | Origen / cálculo |
|---|---|---|---|
| `cita_id` | `bigint` | No | `cita.cita_id` |
| `clinica_id` | `bigint` | No | `cita.clinica_id` (tenant) |
| `clinica_sk` | `bigint` | No | `dim_clinica.clinica_sk` |
| `profesional_sk` | `bigint` | No | `dim_profesional.profesional_sk` |
| `servicio_sk` | `bigint` | No | `dim_servicio.servicio_sk` |
| `estado_id` | `int` | No | `cita.estado_id` (1–5) |
| `estado_codigo` | `string` | No | `RESERVADA`, `ATENDIDA`, `AUSENTE`, `CANCELADA`, `REPROGRAMADA` |
| `cita_origen_id` | `bigint` | Sí | Cita anterior en una reprogramación |
| `inicio_utc` | `timestamp` | No | `cita.inicio` |
| `fin_utc` | `timestamp` | No | `cita.fin` |
| `creada_en_utc` | `timestamp` | No | `cita.creada_en` |
| `actualizada_en_utc` | `timestamp` | No | `cita.actualizada_en` |
| `fecha_inicio_local` | `date` | No | `inicio` convertido a la zona de la clínica |
| `fecha_creacion_local` | `date` | No | `creada_en` convertido a la zona de la clínica |
| `fecha_inicio_sk` | `int` | No | `AAAAMMDD` de `fecha_inicio_local` |
| `fecha_creacion_sk` | `int` | No | `AAAAMMDD` de `fecha_creacion_local` |
| `duracion_min` | `int` | No | `(fin − inicio) / 60`, truncado |
| `anticipacion_horas` | `double` | No | `(inicio − creada_en) / 3600`; puede ser negativa si la cita se creó después de su inicio |
| `es_atendida` | `int` | No | `1` si `estado_id = 2` |
| `es_ausente` | `int` | No | `1` si `estado_id = 3` |
| `es_cancelada` | `int` | No | `1` si `estado_id = 4` |
| `es_reprogramada` | `int` | No | `1` si `estado_id = 5` |
| `version` | `int` | No | `cita.version` (trigger) |
| `cambio_seq` | `bigint` | No | `cita.cambio_seq` (trigger) |
| `lote_id` | `string` | No | Lote que introdujo o actualizó la fila |
| `procesado_en` | `timestamp` | No | `current_timestamp()` de la transformación |
| `anio_mes` | `string` | No | **Partición**: `AAAA-MM` de `fecha_inicio_local` |

## Diccionario de dimensiones

### `dim_clinica`

| Columna | Tipo | Descripción |
|---|---|---|
| `clinica_id` | `bigint` | Clave de negocio |
| `nombre` | `string` | Nombre de la clínica |
| `zona_horaria` | `string` | Zona usada para las fechas locales (p. ej. `America/Costa_Rica`) |
| `activa` | `boolean` | Estado actual (SCD1) |
| `clinica_sk` | `bigint` | Clave sustitutiva estable |

### `dim_profesional`

| Columna | Tipo | Descripción |
|---|---|---|
| `clinica_id` | `bigint` | Tenant |
| `profesional_id` | `bigint` | Clave de negocio |
| `nombre_profesional` | `string` | Nombre |
| `especialidad_id` | `int` | Especialidad actual |
| `especialidad` | `string` | Nombre de la especialidad, o `SIN_ESPECIALIDAD` |
| `activo` | `boolean` | Estado actual (SCD1) |
| `profesional_sk` | `bigint` | Clave sustitutiva estable |

### `dim_servicio`

| Columna | Tipo | Descripción |
|---|---|---|
| `clinica_id` | `bigint` | Tenant |
| `servicio_id` | `bigint` | Clave de negocio |
| `nombre_servicio` | `string` | Nombre |
| `especialidad_id` | `int` | Especialidad requerida |
| `especialidad` | `string` | Nombre de la especialidad, o `SIN_ESPECIALIDAD` |
| `duracion_min` | `int` | Duración vigente del catálogo (no la de la cita) |
| `activo` | `boolean` | Estado actual (SCD1) |
| `servicio_sk` | `bigint` | Clave sustitutiva estable |

### `dim_fecha`

| Columna | Tipo | Descripción |
|---|---|---|
| `fecha_sk` | `int` | `AAAAMMDD` |
| `fecha` | `date` | Fecha local |
| `anio` | `int` | Año |
| `trimestre` | `int` | 1–4 |
| `mes` | `int` | 1–12 |
| `anio_mes` | `string` | `AAAA-MM` |
| `dia` | `int` | Día del mes |
| `dia_semana` | `int` | 1 = domingo … 7 = sábado (convención de Spark) |
| `es_fin_de_semana` | `boolean` | Verdadero para domingo y sábado |

`dim_fecha` cumple **dos roles** en `fact_cita`: fecha de atención (`fecha_inicio_sk`) y fecha de creación de la cita (`fecha_creacion_sk`). No hay una tercera dimensión de fecha; los indicadores usan sobre todo `anio_mes` de la fecha de atención.

## Tablas de control

### `etl_control_cargas`

| Columna | Tipo | Descripción |
|---|---|---|
| `lote_id` | `string` | Lote publicado |
| `actualizado_en_utc` | `timestamp` | Fin de la publicación |
| `citas_leidas` | `bigint` | Filas crudas del lote |
| `citas_validas` | `bigint` | Filas válidas y únicas |
| `citas_cuarentena` | `bigint` | Filas rechazadas |
| `particiones_actualizadas` | `int` | Particiones tocadas por el lote |

Es un histórico *append-only* de publicaciones. El indicador de última actualización lee el máximo por clínica.

### `etl_estado_publicacion`

| Columna | Tipo | Descripción |
|---|---|---|
| `estado` | `string` | `DISPONIBLE`, `PUBLICANDO`, `FALLIDO_BLOQUEADO`, `RECUPERADO_Y_DISPONIBLE` |
| `consultas_habilitadas` | `int` | `1` o `0`; los cinco SQL filtran por `max(consultas_habilitadas) = 1` |

Es el **gate** de consultas. Tiene una sola fila lógica.

## Particionado

`fact_cita` se particiona por `anio_mes` (mes local de la fecha de atención):

| Razón | Efecto |
|---|---|
| Los indicadores agrupan y filtran por mes | Permite *partition pruning*: una consulta de un mes lee una carpeta, no las 12 |
| La publicación es incremental | Solo se reconstruyen las particiones afectadas por el lote |
| El volumen histórico crece sin límite | El costo de una consulta mensual no depende del historial total |
| Las dimensiones son pequeñas | Se reconstruyen completas en cada publicación |

Particiones observadas en el conjunto de rendimiento: 12 (`2026-01` a `2026-12`). En desarrollo, las que generen los datos semilla.

## Ubicaciones y catálogo

| Tabla | Ubicación Parquet | Tabla Hive |
|---|---|---|
| `dim_clinica` | `/datos/warehouse/dim_clinica` | `medicitas_dw.dim_clinica` |
| `dim_profesional` | `/datos/warehouse/dim_profesional` | `medicitas_dw.dim_profesional` |
| `dim_servicio` | `/datos/warehouse/dim_servicio` | `medicitas_dw.dim_servicio` |
| `dim_fecha` | `/datos/warehouse/dim_fecha` | `medicitas_dw.dim_fecha` |
| `fact_cita` | `/datos/warehouse/fact_cita/anio_mes=AAAA-MM/` | `medicitas_dw.fact_cita` (particionada) |
| `etl_control_cargas` | `/datos/warehouse/etl_control_cargas` | `medicitas_dw.etl_control_cargas` |
| `etl_estado_publicacion` | `/datos/warehouse/etl_estado_publicacion/estado.parquet` | `medicitas_dw.etl_estado_publicacion` |

`load.py` crea las tablas con `CREATE EXTERNAL TABLE IF NOT EXISTS ... STORED AS PARQUET LOCATION ...` y ejecuta `MSCK REPAIR TABLE fact_cita` para registrar particiones nuevas. `warehouse_init` hace la creación inicial vacía para que Superset pueda importar sus datasets antes de la primera carga.

## Integridad que el catálogo no impone

Hive Metastore es un catálogo, no un motor transaccional. Las tablas externas **no** tienen `PRIMARY KEY`, `FOREIGN KEY`, `UNIQUE` ni `CHECK`. Por tanto:

| Validación | Dónde vive realmente |
|---|---|
| Una fila por `(clinica_id, cita_id)` | Deduplicación en `transform.py` y reconstrucción por partición |
| `*_sk` existen en su dimensión | *Left join* + cuarentena en `transform.py`; una referencia rota no entra al hecho |
| `fin > inicio`, `version >= 1`, estados válidos | Reglas de cuarentena en `transform.py` |
| Coherencia entre `clinica_id` y las dimensiones | Deduplicación y *join* por `(clinica_id, id)` |
| Una sola fila en `etl_estado_publicacion` | Escritura atómica de un archivo `estado.parquet` que se reemplaza |
| Aislamiento por clínica en consultas | RLS de Superset, no del catálogo |

Si alguien escribe Parquet directamente en `/datos/warehouse`, el catálogo lo aceptará sin validar nada. La integridad depende de que la publicación pase por `load.py`.
