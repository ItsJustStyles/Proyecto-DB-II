Etapa de Transformacion (`transform.py`)

Este script toma los lotes crudos extraídos en Parquet desde `/datos/crudos`, aplica reglas de limpieza y negocio con PySpark y deja las tablas listas en `/datos/staging`.

¿Qué hace paso a paso?

1 Busca lotes pendientes: Revisa `/datos/checkpoint/transformacion.json` para procesar solo los lotes que aun no han sido transformados.

2 Deduplica por versión: Si una misma cita tuvo varios cambios dentro del lote, se queda únicamente con el registro más reciente usando `version` y `cambio_seq`.

3 Valida datos y manda a cuarentena: Verifica que la cita tenga clínica, profesional, servicio y estado válidos, que la fecha de fin sea mayor a la de inicio y que si está reprogramada tenga `cita_origen_id`. Si falla alguna regla, la cita no entra al modelo y se guarda en `/datos/cuarentena` con el motivo del rechazo.

4 Ajusta zonas horarias: Convierte las fechas `inicio` y `creada_en` desde UTC a la zona horaria propia de cada clínica (`America/Costa_Rica`, por ejemplo) para calcular el mes de partición (`anio_mes`).

5 Arma el modelo estrella:
   Genera las dimensiones (`dim_clinica`, `dim_profesional`, `dim_servicio`, `dim_fecha`) manteniendo las mismas claves sustitutas (`*_sk`) que ya existían en el warehouse (SCD Tipo 1).
   Construye `fact_cita` con las claves de las dimensiones, las métricas (`duracion_min`, `anticipacion_horas`) y banderas `0/1` por estado (`es_atendida`, `es_ausente`, `es_cancelada`, `es_reprogramada`).

6 Guarda en staging: Escribe el resultado en `/datos/staging/<lote_id>` y actualiza el checkpoint de transformación.