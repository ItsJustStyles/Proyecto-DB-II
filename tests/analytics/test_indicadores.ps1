# Prueba de los cuatro indicadores y conciliacion en Superset (E2-9, CA6).
# Ejecutar desde la raiz:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_indicadores.ps1

$URI = "thrift://hive-metastore:9083"
$RAIZ = (Get-Location).Path
$SCRIPT_PY = Join-Path $PSScriptRoot "indicadores\test_indicadores.py"
$SCRIPT_SUP = Join-Path $PSScriptRoot "indicadores\conciliar_superset.py"

if (-not (docker compose ps --status running -q hive_metastore)) {
    Write-Host "hive_metastore no esta arriba. Ejecute: docker compose up -d"
    exit 1
}
if (-not (docker compose ps --status running -q etl-worker)) {
    Write-Host "etl-worker no esta arriba. Ejecute: docker compose up -d"
    exit 1
}

$fallos = 0

# Copiar SQL y esperados al contenedor activo para no levantar otro contenedor con volumenes
docker exec medicitas_etl_runner mkdir -p /tmp/sql_ca6 /tmp/prueba_ca6
docker cp "${RAIZ}\analytics\sql\." medicitas_etl_runner:/tmp/sql_ca6/
docker cp "${RAIZ}\tests\analytics\indicadores\." medicitas_etl_runner:/tmp/prueba_ca6/

Get-Content -Raw $SCRIPT_PY |
    docker exec -i `
        -e "HIVE_METASTORE_URI=$URI" `
        -e "SQL_DIR=/tmp/sql_ca6" `
        -e "PRUEBA_DIR=/tmp/prueba_ca6" `
        -e "SPARK_DRIVER_MEMORY=512m" `
        medicitas_etl_runner python - 2>&1 |
    Select-String -Pattern '^\[PASA\]|^\[FALLA\]|^        |Error|Exception' |
    ForEach-Object {
        $line = $_.Line
        Write-Host $line
        if ($line -match '^\[FALLA\]') { $fallos++ }
    }
if ($LASTEXITCODE -ne 0 -and $fallos -eq 0) { $fallos++ }

if ((docker compose ps --status running -q superset) -and (docker compose ps --status running -q spark-thrift-server)) {
    python $SCRIPT_SUP 2>&1 | ForEach-Object {
        $line = "$_"
        Write-Host $line
        if ($line -match '^\[FALLA\]') { $fallos++ }
    }
    if ($LASTEXITCODE -ne 0 -and $fallos -eq 0) { $fallos++ }
} else {
    Write-Host "[FALLA] s0. Superset o spark-thrift-server no estan arriba para verificar visualizaciones"
    $fallos++
}

if ($fallos -eq 0) {
    Write-Host "`nTodo paso."
    exit 0
}
Write-Host "`n$fallos verificaciones fallaron."
exit 1