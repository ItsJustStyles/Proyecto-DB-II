# Prueba del Hive Metastore

Ejecutar desde la raíz del proyecto.

## 1. Levantar

```powershell
docker compose up --build -d metastore_db hive_metastore
```
El primer arranque de `hive_metastore` puede tardar uno o dos minutos: descarga la imagen y crea el esquema de Hive en PostgreSQL.

## 2. Correr el test

```powershell
python -m pytest tests/analytics/test_metastore.py -v
```

Si `METASTORE_USER` o `METASTORE_DB_NAME` del `.env` no son `metastore`, cambiar las constantes `USUARIO_DB` y `NOMBRE_DB` en `tests/analytics/test_metastore.py`.

El test crea y borra una base llamada `prueba_metastore`. No toca las tablas del warehouse.

## Resultado esperado

Cada paso aparece como `PASSED`; si falla, `FAILED` incluye la salida del comando ejecutado.

| Prueba | Verifica |
|---|---|
| 1 | `metastore_db` está sano |
| 2 | `hive_metastore` está sano y responde en el puerto 9083 |
| 3 | El esquema de Hive (`DBS`, `TBLS`, `PARTITIONS`) existe en PostgreSQL |
| 4 | El metastore puede escribir en el volumen compartido `/datos` |
| 5 | Spark, desde el ETL, registra una base en el metastore |
| 6 | Esa base queda guardada en PostgreSQL |
| 7 | Tras reiniciar `metastore_db` y `hive_metastore`, una sesión nueva de Spark sigue viendo la base |
| 8 | La base de prueba se borra |

## Si falla

| Prueba | Causa probable | Qué revisar |
|---|---|---|
| 1 | Clave o volumen | `docker compose logs metastore_db --tail 30` |
| 2 | Conexión, driver o `schematool` | `docker compose logs hive_metastore --tail 60` |
| 3 | El esquema no se creó | Los mismos logs de `hive_metastore` |
| 4 | Permisos en `/datos` | Que `hive_metastore` tenga `user: root` y el volumen `etl_datos` |
| 5 | Versión del cliente de Spark contra Hive 3.1.3, o `HIVE_METASTORE_URI` | La salida completa del test |
| 7 | El catálogo no persiste | Que `metastore_dbdata` esté declarado en `volumes:` |