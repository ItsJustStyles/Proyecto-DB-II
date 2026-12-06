# Prueba de Spark Thrift Server. Ejecutar desde la raiz del proyecto:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_thrift_server.ps1
# Antes:
#   docker compose up --build -d etl-worker metastore_db hive_metastore spark-thrift-server
#   docker compose exec etl-worker python run_etl.py

$ESPERA_MAX_SEG = 240
$REINTENTOS_SQL = 12
$DW_DATABASE = if ($env:DW_DATABASE) { $env:DW_DATABASE } else { "medicitas_dw" }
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

function Beeline([string]$sql) {
    $sparkHome = (docker compose exec -T spark-thrift-server printenv SPARK_HOME | Select-Object -First 1).Trim()
    if (-not $sparkHome) {
        return @{ Salida = "SPARK_HOME no esta definido en el contenedor"; Codigo = 1 }
    }

    for ($intento = 1; $intento -le $REINTENTOS_SQL; $intento++) {
        $salida = docker compose exec -T spark-thrift-server "$sparkHome/bin/beeline" `
            --silent=true --showHeader=false --outputformat=csv2 `
            -u jdbc:hive2://localhost:10000/default -n spark -p spark `
            -e $sql 2>&1 | Out-String
        $codigo = $LASTEXITCODE
        if ($codigo -eq 0) {
            return @{ Salida = $salida; Codigo = $codigo }
        }
        Start-Sleep -Seconds 5
    }
    return @{ Salida = $salida; Codigo = $codigo }
}

function ContarHechos {
    $r = Beeline "SELECT CONCAT('__COUNT__=', COUNT(*)) FROM $DW_DATABASE.fact_cita;"
    if ($r.Codigo -ne 0) { return -1 }
    $match = [regex]::Match($r.Salida, "__COUNT__=(\d+)")
    if (-not $match.Success) { return -1 }
    return [int]$match.Groups[1].Value
}

$sanoMeta = EsperarSano "hive_metastore"
Verificar "1. hive_metastore esta sano" $sanoMeta (docker compose logs hive_metastore --tail 40 | Out-String)
if ($script:fallos -gt 0) { exit 1 }

$sanoSpark = EsperarSano "spark-thrift-server"
Verificar "2. spark-thrift-server esta sano en el puerto 10000" $sanoSpark (docker compose logs spark-thrift-server --tail 60 | Out-String)
if ($script:fallos -gt 0) { exit 1 }

$r = Beeline "SHOW DATABASES;"
Verificar "3. Una sesion Beeline nueva encuentra $DW_DATABASE" `
    ($r.Codigo -eq 0 -and $r.Salida -match "(?m)^$([regex]::Escape($DW_DATABASE))\s*$") $r.Salida
if ($script:fallos -gt 0) { exit 1 }

$r = Beeline "SHOW TABLES IN $DW_DATABASE;"
$tablas = @("fact_cita", "dim_clinica", "dim_fecha", "dim_profesional", "dim_servicio", "etl_control_cargas")
$tablasVisibles = @($tablas | Where-Object { $r.Salida -match "(?m)^$([regex]::Escape($DW_DATABASE)),$([regex]::Escape($_))," })
Verificar "4. La sesion encuentra las seis tablas esperadas" `
    ($r.Codigo -eq 0 -and $tablasVisibles.Count -eq $tablas.Count) $r.Salida
if ($script:fallos -gt 0) { exit 1 }

$antes = ContarHechos
Verificar "5. fact_cita es consultable y contiene hechos" ($antes -gt 0) "Conteo obtenido: $antes"
if ($script:fallos -gt 0) { exit 1 }

docker compose restart hive_metastore | Out-Null
$sanoMeta = EsperarSano "hive_metastore"
Verificar "6. hive_metastore vuelve a estar sano tras reiniciarse" $sanoMeta (docker compose logs hive_metastore --tail 40 | Out-String)
if ($script:fallos -gt 0) { exit 1 }

docker compose restart spark-thrift-server | Out-Null
$sanoSpark = EsperarSano "spark-thrift-server"
Verificar "7. spark-thrift-server vuelve a estar sano tras reiniciarse" $sanoSpark (docker compose logs spark-thrift-server --tail 60 | Out-String)
if ($script:fallos -gt 0) { exit 1 }

$r = Beeline "SHOW TABLES IN $DW_DATABASE;"
$despues = ContarHechos
Verificar "8. Una sesion nueva conserva las tablas y el numero de hechos" `
    ($r.Codigo -eq 0 -and $r.Salida -match "fact_cita" -and $despues -eq $antes) `
    "Conteo antes: $antes; conteo despues: $despues`n$($r.Salida)"

if ($script:fallos -eq 0) {
    Write-Host "`nTodo paso." -ForegroundColor Green
    exit 0
}
Write-Host "`n$($script:fallos) verificaciones fallaron." -ForegroundColor Red
exit 1
