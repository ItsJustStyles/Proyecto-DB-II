#!/usr/bin/env bash
set -euo pipefail

: "${HIVE_METASTORE_URI:?HIVE_METASTORE_URI es obligatorio}"

SPARK_HOME="${SPARK_HOME:-/usr/local/lib/python3.12/site-packages/pyspark}"
DATOS_DIR="${DATOS_DIR:-/datos}"
WAREHOUSE_DIR="${WAREHOUSE_DIR:-${DATOS_DIR}/warehouse}"
SPARK_MASTER="${SPARK_MASTER:-local[2]}"
SPARK_THRIFT_BIND_HOST="${SPARK_THRIFT_BIND_HOST:-0.0.0.0}"
SPARK_THRIFT_PORT="${SPARK_THRIFT_PORT:-10000}"
ZONA_HORARIA="${ZONA_HORARIA:-UTC}"

exec "${SPARK_HOME}/bin/spark-submit" \
  --class org.apache.spark.sql.hive.thriftserver.HiveThriftServer2 \
  --name "MediCitas Spark Thrift Server" \
  --master "${SPARK_MASTER}" \
  --conf "spark.sql.catalogImplementation=hive" \
  --conf "spark.hadoop.hive.metastore.uris=${HIVE_METASTORE_URI}" \
  --conf "spark.sql.warehouse.dir=${WAREHOUSE_DIR}" \
  --conf "spark.sql.session.timeZone=${ZONA_HORARIA}" \
  --conf "spark.ui.enabled=false" \
  --conf "spark.hadoop.hive.server2.thrift.bind.host=${SPARK_THRIFT_BIND_HOST}" \
  --conf "spark.hadoop.hive.server2.thrift.port=${SPARK_THRIFT_PORT}" \
  --conf "spark.hadoop.hive.server2.authentication=NONE" \
  --conf "spark.hadoop.hive.server2.enable.doAs=false"
