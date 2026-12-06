# Prueba de persistencia de catalogo y warehouse tras reinicio (CA1, E2-7, E2-11).
# Ejecutar desde la raiz del proyecto:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_ca1_instalacion.ps1
#
# Requisitos: stack levantado (metastore_db, hive_metastore, spark-thrift-server, superset).

$ESPERA_MAX_SEG = 180
$DW_DB = if ($env:DW_DATABASE) { $env:DW_DATABASE } else { "medicitas_dw" }
$script:fallos = 0

foreach ($svc in @("hive_metastore", "spark-thrift-server", "superset")) {
    if (-not (docker compose ps --status running -q $svc)) {
        Write-Host "$svc no esta arriba. Levante el stack antes de correr la prueba."
        exit 1
    }
}

function Verificar($nombre, $condicion, $detalle) {
    if ($condicion) {
        Write-Host "[PASA]  $nombre" -ForegroundColor Green
    } else {
        Write-Host "[FALLA] $nombre" -ForegroundColor Red
        if ($detalle) { Write-Host (($detalle -split "`n" | Select-Object -Last 15) -join "`n") }
        $script:fallos++
    }
}

function EsperarSano($servicio) {
    $limite = (Get-Date).AddSeconds($ESPERA_MAX_SEG)
    while ((Get-Date) -lt $limite) {
        $id = docker compose ps -q $servicio
        if ($id) {
            $estado = docker inspect --format '{{.State.Health.Status}}' $id 2>$null
            if ($estado -eq "healthy") { return $true }
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

function ConsultarThrift($etiqueta) {
    $py = @"
import os
from pyhive import hive

db = os.environ.get("DW_DATABASE", "medicitas_dw")
conn = hive.Connection(host="spark-thrift-server", port=10000, username="spark", database=db)
cur = conn.cursor()
cur.execute(f"SHOW TABLES IN {db}")
tablas = {r[1] for r in cur.fetchall()}
requeridas = {"fact_cita", "dim_clinica", "dim_profesional", "dim_servicio"}
faltantes = requeridas - tablas
assert not faltantes, f"Faltan tablas en {db}: {faltantes}"
conteos = {}
for t in sorted(requeridas):
    cur.execute(f"SELECT COUNT(*) FROM {db}.{t}")
    conteos[t] = cur.fetchone()[0]
print("OK_THRIFT|" + ",".join(f"{k}={v}" for k, v in conteos.items()))
conn.close()
"@
    $salida = $py | docker compose exec -T -e "DW_DATABASE=$DW_DB" superset /app/.venv/bin/python - 2>&1 | Out-String
    return @{ Salida = $salida; Codigo = $LASTEXITCODE }
}

Write-Host "=== Prueba CA1: Persistencia del warehouse en $DW_DB ==="

# 1. Servicios requeridos sanos
$sanidadInicial = (EsperarSano "hive_metastore") -and (EsperarSano "spark-thrift-server") -and (EsperarSano "superset")
Verificar "1. Hive Metastore, Spark Thrift Server y Superset estan sanos" $sanidadInicial $null
if ($script:fallos -gt 0) { exit 1 }

# 2. DAG de Airflow cargado (si airflow esta levantado)
if (docker compose ps --status running -q airflow) {
    $dagsOut = docker compose exec -T airflow airflow dags list 2>&1 | Out-String
    $dagOk = $dagsOut -match 'medicitas'
    Verificar "2. DAG de Airflow cargado y disponible" $dagOk $dagsOut
}

# 3. Consulta inicial sobre tablas registradas en medicitas_dw
$antes = ConsultarThrift "antes"
$lineaAntes = ($antes.Salida -split "`n" | Where-Object { $_ -match '^OK_THRIFT\|' } | Select-Object -First 1).Trim()
Verificar "3. Tablas de $DW_DB consultables por nombre sin vistas temporales ($lineaAntes)" ($antes.Codigo -eq 0 -and [bool]$lineaAntes) $antes.Salida
if ($script:fallos -gt 0) { exit 1 }

# 4. Reinicio escalonado de Hive Metastore y Spark Thrift Server
docker compose restart hive_metastore | Out-Null
$okMeta = EsperarSano "hive_metastore"
docker compose restart spark-thrift-server | Out-Null
$okSpark = EsperarSano "spark-thrift-server"
Verificar "4. Hive Metastore y Spark Thrift Server vuelven a healthy tras reiniciar" ($okMeta -and $okSpark) $null

# 5. Sesion nueva sigue consultando las tablas con los mismos conteos
$despues = ConsultarThrift "despues"
$lineaDespues = ($despues.Salida -split "`n" | Where-Object { $_ -match '^OK_THRIFT\|' } | Select-Object -First 1).Trim()
Verificar "5. Sesion nueva conserva tablas y conteos tras reiniciar ($lineaDespues)" ($despues.Codigo -eq 0 -and $lineaAntes -eq $lineaDespues) "$lineaAntes vs $lineaDespues"

if ($fallos -eq 0) {
    Write-Host "`nTodo paso." -ForegroundColor Green
    exit 0
}
Write-Host "`n$($fallos) verificaciones fallaron." -ForegroundColor Red
exit 1