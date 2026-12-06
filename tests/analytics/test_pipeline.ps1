# Prueba del pipeline completo (CA2, CA3, CA4, CA5). Ejecutar desde la raiz:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_pipeline.ps1
#
# Requisitos: stack levantado (db, keycloak, app, etl-worker, hive_metastore, spark-thrift-server).
# La prueba modifica el OLTP (crea y cancela una cita desde la API) y publica en el warehouse.

$RAIZ = (Get-Location).Path
$SCRIPT_PY = Join-Path $PSScriptRoot "pipeline\test_pipeline_completo.py"
$URI = "thrift://hive-metastore:9083"

if (-not (docker compose ps --status running -q etl-worker)) {
    Write-Host "etl-worker no esta arriba. Ejecute: docker compose up --build -d etl-worker"
    exit 1
}
if (-not (docker compose ps --status running -q app)) {
    Write-Host "app no esta arriba. Ejecute: docker compose up --build -d app"
    exit 1
}

Get-Content -Raw $SCRIPT_PY |
    docker compose run --rm -T --no-deps `
        -v "${RAIZ}\analytics\sql:/sql:ro" `
        -e "HIVE_METASTORE_URI=$URI" `
        --entrypoint python etl-worker - 2>&1 |
    Select-String -Pattern '^\[PASA\]|^\[FALLA\]|^        |^Todo paso|fallaron|Error|Exception' |
    ForEach-Object { $_.Line }
exit $LASTEXITCODE
