# Prueba del Hive Metastore. Ejecutar desde la raiz del proyecto:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_metastore.ps1
# Antes: docker compose up --build -d metastore_db hive_metastore
#        docker compose build etl-worker

# Constantes
$ESPERA_MAX_SEG = 240
$URI = "thrift://hive-metastore:9083"
$SCRIPT_SPARK = Join-Path $PSScriptRoot "metastore\prueba_metastore_spark.py"
$BASE_PRUEBA = "prueba_metastore"
# Deben coincidir con METASTORE_USER y METASTORE_DB_NAME del .env
$USUARIO_DB = "metastore"
$NOMBRE_DB = "metastore"

$script:fallos = 0

function Verificar($nombre, $condicion, $detalle) {
    if ($condicion) {
        Write-Host "[PASA]  $nombre" -ForegroundColor Green
    } else {
        Write-Host "[FALLA] $nombre" -ForegroundColor Red
        if ($detalle) { Write-Host (($detalle -split "`n" | Select-Object -Last 25) -join "`n") }
        $script:fallos++
    }
}

function EsperarSano($servicio) {
    $limite = (Get-Date).AddSeconds($ESPERA_MAX_SEG)
    while ((Get-Date) -lt $limite) {
        $id = docker compose ps -q $servicio
        if ($id) {
            $estado = docker inspect --format '{{.State.Health.Status}}' $id
            if ($estado -eq "healthy") { return $true }
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

function SQL($consulta) {
    return ($consulta | docker compose exec -T metastore_db psql -U $USUARIO_DB -d $NOMBRE_DB -tA 2>&1 | Out-String).Trim()
}

function Spark($modo) {
    $salida = Get-Content -Raw $SCRIPT_SPARK |
        docker compose run --rm -T --no-deps --entrypoint python -e "HIVE_METASTORE_URI=$URI" etl-worker - $modo 2>&1 | Out-String
    return @{ Salida = $salida; Codigo = $LASTEXITCODE }
}

Verificar "1. metastore_db esta sano" (EsperarSano "metastore_db") $null
if ($script:fallos -gt 0) { exit 1 }

Verificar "2. hive_metastore esta sano (puerto 9083)" (EsperarSano "hive_metastore") (docker compose logs hive_metastore --tail 40 | Out-String)
if ($script:fallos -gt 0) { exit 1 }

$tablas = SQL "select count(*) from information_schema.tables where table_name in ('DBS','TBLS','PARTITIONS');"
Verificar "3. El esquema de Hive existe en PostgreSQL" ($tablas -eq "3") "Tablas encontradas: $tablas"

docker compose exec -T hive_metastore bash -c "touch /datos/.prueba_metastore && rm /datos/.prueba_metastore" | Out-Null
Verificar "4. El metastore escribe en el volumen compartido /datos" ($LASTEXITCODE -eq 0) $null

$r = Spark "crear"
Verificar "5. Spark registra una base en el metastore" ($r.Codigo -eq 0 -and $r.Salida -match "OK crear") $r.Salida
if ($script:fallos -gt 0) { exit 1 }

$n = SQL "select count(*) from ""DBS"" where ""NAME"" = '$BASE_PRUEBA';"
Verificar "6. La base queda guardada en PostgreSQL" ($n -eq "1") "Filas: $n"

docker compose restart hive_metastore metastore_db | Out-Null
$sano = (EsperarSano "metastore_db") -and (EsperarSano "hive_metastore")
Verificar "7a. Los servicios vuelven a estar sanos tras reiniciar" $sano $null
$r = Spark "verificar"
Verificar "7b. Una sesion nueva sigue viendo la base tras reiniciar" ($r.Codigo -eq 0 -and $r.Salida -match "OK verificar") $r.Salida

$r = Spark "borrar"
Verificar "8. Limpieza de la base de prueba" ($r.Codigo -eq 0) $r.Salida

if ($script:fallos -eq 0) {
    Write-Host "`nTodo paso." -ForegroundColor Green
    exit 0
}
Write-Host "`n$($script:fallos) verificaciones fallaron." -ForegroundColor Red
exit 1