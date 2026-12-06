Etapa de Carga (`load.py`)

Este script toma los datos ya transformados desde `/datos/staging` y los publica de forma segura en el Data Warehouse (`/datos/warehouse`).

¿Que hace paso a paso?

1 Bloqueo de ejecución: Crea un archivo `.lock` para evitar que dos cargas corran al mismo tiempo y dañen los archivos.

2 Busca lotes listos para publicar: Lee `/datos/checkpoint/carga.json` y procesa en orden los lotes pendientes en `/datos/staging`.

3 Publica dimensiones: Reemplaza los archivos Parquet de `dim_clinica`, `dim_profesional`, `dim_servicio` y `dim_fecha` con la versión actualizada.

4 Actualiza `fact_cita` por partición:
    Identifica únicamente los meses (`anio_mes`) afectados por el lote nuevo.
    Combina las citas que ya estaban publicadas en esos meses con las citas nuevas del lote (si una cita se actualizó, prevalece la versión más alta).
    Reescribe solo esas particiones mensuales usando un directorio temporal y respaldo previo: si algo falla a mitad de camino, restaura el respaldo automáticamente para no dejar tablas corruptas.

5 Registra en catálogo y guarda control:** Si está configurado `HIVE_METASTORE_URI`, crea/actualiza las tablas externas en `medicitas_dw` y repara las particiones; además guarda la marca de última actualización en `etl_control_cargas` y avanza el checkpoint de carga.