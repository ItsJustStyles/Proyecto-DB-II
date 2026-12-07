# Transformación y cuarentena

`analytics/etl/transform.py` toma un lote crudo de `/datos/crudos`, aplica reglas de calidad y de negocio con PySpark y deja en `/datos/staging` las dimensiones y las particiones de `fact_cita` listas para publicar. Solo procesa lotes cuyo manifiesto esté en `COMPLETO`.

## Pasos

1. **Buscar lotes pendientes.** Compara `/datos/checkpoint/transformacion.json` (`ultimo_lote_id`) con los directorios `lote_*` de `/datos/crudos`. Procesa en orden y salta los que no tienen manifiesto `COMPLETO`.
2. **Construir dimensiones.** Lee las dimensiones crudas y arma `dim_clinica`, `dim_profesional` (enriquecida con el nombre de la especialidad), `dim_servicio` (ídem) y `dim_fecha`.
3. **Validar y separar cuarentena.** Aplica las reglas de la tabla siguiente. Las filas con algún motivo no entran al modelo; se escriben en `/datos/cuarentena/<lote>/` con `motivo_rechazo` y `rechazado_en`.
4. **Deduplicar dentro del lote.** Por `(clinica_id, cita_id)` se queda la fila con `version` y `cambio_seq` más altos. Una cita puede cambiar varias veces dentro de la misma ventana de extracción.
5. **Reconstruir solo las particiones afectadas.** Detecta los `anio_mes` del lote y también los que ya contenían esas citas en el warehouse (por si una reprogramación cambió la fecha). Une el warehouse anterior de esas particiones con el lote y vuelve a deduplicar por versión. Así una versión antigua no revierte una más reciente.
6. **Calcular hechos y banderas.** Deriva `duracion_min`, `anticipacion_horas`, `fecha_inicio_local`, `fecha_creacion_local`, claves `*_sk` de fecha y banderas `es_atendida`, `es_ausente`, `es_cancelada`, `es_reprogramada`.
7. **Escribir staging de forma atómica.** Escribe en `<lote>.tmp`, guarda `manifiesto_transform.json` con `estado: LISTO_PARA_PUBLICAR`, renombra a `lote_*` y solo entonces avanza el checkpoint de transformación.

## Reglas de validación

| Regla | Motivo de rechazo |
|---|---|
| `cita_id`, `clinica_id`, `profesional_id`, `servicio_id`, `estado_id` no nulos | `*_id nulo` |
| `estado_id` en `1..5` | `estado_id fuera de catalogo` |
| `inicio`, `fin`, `creada_en` no nulos | `marca temporal nula` |
| `fin > inicio` | `fin menor o igual a inicio` |
| `version >= 1` | `version invalida` |
| `clinica_id` existe en `dim_clinica` | `clinica_id inexistente en dim_clinica` |
| `profesional_id` existe en esa clínica | `profesional_id inexistente en clinica` |
| `servicio_id` existe en esa clínica | `servicio_id inexistente en clinica` |

Una fila puede acumular varios motivos, separados por `; `. La cuarentena es un artefacto de diagnóstico, no una tabla del warehouse.

## Claves sustitutas estables (SCD Tipo 1)

`_asignar_sk_estable()` conserva las `*_sk` que ya existen en el warehouse y asigna las nuevas de forma secuencial y determinista (ordenadas por clave de negocio) por encima del máximo actual. Las claves de negocio son:

| Dimensión | Clave de negocio | Clave sustitutiva |
|---|---|---|
| `dim_clinica` | `clinica_id` | `clinica_sk` |
| `dim_profesional` | `(clinica_id, profesional_id)` | `profesional_sk` |
| `dim_servicio` | `(clinica_id, servicio_id)` | `servicio_sk` |
| `dim_fecha` | `fecha` | `fecha_sk` = `AAAAMMDD` |

Es **SCD Tipo 1**: si cambia un atributo (nombre, especialidad, estado activo), se actualiza el valor y se conserva la misma `*_sk`. No se guarda historial de versiones de dimensión. La consecuencia se documenta en [`warehouse.md`](warehouse.md).

`dim_fecha` se construye con las fechas locales de **inicio** y de **creación**, unidas a las fechas que ya existían. Cada fecha aporta `anio`, `trimestre`, `mes`, `anio_mes`, `dia`, `dia_semana` y `es_fin_de_semana`.

## Zonas horarias

`inicio` y `creada_en` se convierten de UTC a la zona horaria de la clínica (`dim_clinica.zona_horaria`, por defecto `America/Costa_Rica`) para calcular el día local, el mes de partición y las claves de fecha. Los instantes originales se conservan como `inicio_utc`, `fin_utc`, `creada_en_utc` y `actualizada_en_utc`.

## Manifiesto de staging

```json
{
  "lote_id": "lote_20261205T120000000000Z",
  "estado": "LISTO_PARA_PUBLICAR",
  "leidas": 15,
  "validas_unicas": 14,
  "rechazadas_cuarentena": 1,
  "particiones_afectadas": ["2026-11"],
  "dimensiones": {"dim_clinica": 2, "dim_profesional": 4, "dim_servicio": 5, "dim_fecha": 12}
}
```

## Pruebas

| Prueba | Qué verifica |
|---|---|
| `tests/analytics/test_pipeline.py` | Pipeline completo: extracción → transformación → validación → carga, con manifiestos y particiones publicadas |
| `tests/analytics/test_indicadores.py` | Conjunto de control de 15 citas calculado a mano; incluye periodos vacíos y reprogramadas |

> Limitación conocida: no hay una prueba automatizada que alimente dos versiones de la misma cita **dentro de un mismo lote** para ejercer la deduplicación intra-lote. El código la implementa (ventana por `version`/`cambio_seq`), pero la prueba de CA3 queda pendiente.
