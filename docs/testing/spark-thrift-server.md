# Prueba de Spark Thrift Server

Spark Thrift Server expone el warehouse como un endpoint SQL JDBC/ODBC. Superset se conectará a este servicio; no consultará PostgreSQL ni el Hive Metastore como si fueran el warehouse.

Ejecutar desde la raíz del proyecto, en PowerShell.

## Arquitectura

```text
etl-worker ── publica Parquet ──┐
                                ├── volumen /datos
hive_metastore ── catálogo ────┘        │
                                         ▼
                              spark-thrift-server:10000
                                         │
                              Beeline / Superset / JDBC
```

El servicio usa la misma versión de Spark que el ETL y comparte con él:

- el catálogo Hive en `hive-metastore:9083`;
- el warehouse Parquet en `/datos/warehouse`;
- la zona horaria `UTC`.

## 1. Levantar el servicio

```powershell
docker compose up -d --build
```

La primera construcción de la imagen de Analytics descarga PySpark y puede tardar varios minutos. Después, Compose registra el contenedor `medicitas_spark_thrift_server` y publica el puerto `10000` únicamente en `127.0.0.1` del host.

Comprobar su estado:

```powershell
docker compose ps spark-thrift-server hive_metastore
docker compose logs spark-thrift-server --tail 60
```

El log debe contener estas dos líneas:

```text
Connected to metastore.
HiveThriftServer2 started
```

## 2. Consultar con Beeline

Beeline viene dentro de la misma imagen de PySpark:

```powershell
docker compose exec -T spark-thrift-server `
  /usr/local/lib/python3.12/site-packages/pyspark/bin/beeline `
  --silent=true --showHeader=false --outputformat=csv2 `
  -u jdbc:hive2://localhost:10000/default -n spark -p spark `
  -e "SHOW DATABASES; SHOW TABLES IN medicitas_dw; SELECT COUNT(*) FROM medicitas_dw.fact_cita;"
```

El servidor está configurado con autenticación `NONE` para uso local. La contraseña `spark` es un valor no vacío que Beeline exige en la línea de comandos; el servidor la ignora.

Desde otro servicio de Compose, el endpoint será:

```text
jdbc:hive2://spark-thrift-server:10000/medicitas_dw
```

## 3. Ejecutar la prueba reproducible

```powershell
powershell -ExecutionPolicy Bypass -File tests\analytics\test_thrift_server.ps1
```

La prueba verifica ocho condiciones:

1. `hive_metastore` está sano.
2. `spark-thrift-server` está sano.
3. Una sesión Beeline nueva encuentra `medicitas_dw`.
4. La sesión encuentra las seis tablas publicadas.
5. `fact_cita` es consultable y contiene hechos.
6. `hive_metastore` vuelve a estar sano después de reiniciarse.
7. `spark-thrift-server` vuelve a estar sano después de reiniciarse.
8. Una sesión nueva conserva las tablas y el mismo número de hechos.

## 4. Por qué existe el launcher

La imagen usa el paquete PySpark instalado con `pip`, que no incluye `sbin/start-thriftserver.sh` de la distribución oficial de Apache Spark. `analytics/bin/start-thrift-server.sh` ejecuta directamente la clase oficial:

```text
org.apache.spark.sql.hive.thriftserver.HiveThriftServer2
```

El script deja explícitos el catálogo, el warehouse, la zona horaria, el puerto y el modo local. Se ejecuta en primer plano mediante `exec`, de modo que Docker puede administrar correctamente el proceso y enviarle señales.

No se debe cambiar `spark.hadoop.hive.metastore.uris` por `hive.metastore.uris`: al usar `spark-submit`, Spark descarta la segunda forma y abriría un metastore Derby local en vez del metastore compartido.

## Si falla

| Síntoma | Causa probable | Qué revisar |
|---|---|---|
| El contenedor reinicia en bucle | Java no inició o falta una clase de Spark | `docker compose logs spark-thrift-server --tail 100` |
| `SHOW DATABASES` no lista `medicitas_dw` | El ETL aún no la creó | Ejecutar `docker compose exec etl-worker python run_etl.py` |
| Beeline solicita contraseña | Falta `-p` o se cerró la entrada estándar | Usar `-n spark -p spark` |
| La prueba encuentra cero hechos | El warehouse está vacío | Ejecutar primero el ETL |
| El log dice `DERBY` | El metastore remoto no fue configurado | Confirmar `spark.hadoop.hive.metastore.uris` en el launcher |
| La conexión funciona localmente pero no desde Superset | DNS o puerto interno incorrecto | Usar `spark-thrift-server:10000`, no `localhost` |

## Limpieza

Para detener únicamente este servicio:

```powershell
docker compose stop spark-thrift-server
```

No usar `docker compose down -v` si se necesita conservar el OLTP, el warehouse Parquet, el catálogo Hive o los checkpoints del ETL: `-v` elimina todos esos volúmenes.
