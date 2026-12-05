# Prueba de los cuatro indicadores sobre un conjunto de control. Ejecutar desde la raiz:
#   powershell -ExecutionPolicy Bypass -File Tests\test_indicadores.ps1

# Constantes
$URI = "thrift://hive-metastore:9083"
$RAIZ = (Get-Location).Path
$SCRIPT_PY = Join-Path $PSScriptRoot "indicadores\test_indicadores.py"

if (-not (docker compose ps --status running -q hive_metastore)) {
    Write-Host "hive_metastore no esta arriba. Ejecute: docker compose up --build -d metastore_db hive_metastore"
    exit 1
}

Get-Content -Raw $SCRIPT_PY |
    docker compose run --rm -T --no-deps `
        -v "${RAIZ}\Analytics\sql:/sql:ro" `
        -v "${RAIZ}\Tests\indicadores:/prueba:ro" `
        --entrypoint python -e "HIVE_METASTORE_URI=$URI" etl-worker - 2>&1 |
    Select-String -Pattern '^\[PASA\]|^\[FALLA\]|^        |^Todo paso|fallaron|Error|Exception' |
    ForEach-Object { $_.Line }
exit $LASTEXITCODE