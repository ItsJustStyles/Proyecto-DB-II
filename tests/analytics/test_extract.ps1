# Prueba de la extraccion (CA4: corte, punto de control y recuperacion).
# Ejecutar desde la raiz:
#   powershell -ExecutionPolicy Bypass -File tests\analytics\test_extract.ps1
$SQL_TOCAR_CITA = "UPDATE cita SET motivo_cancelacion = motivo_cancelacion WHERE cita_id = (SELECT min(cita_id) FROM cita);"
$CRUDOS = "/datos/crudos"
$CHECKPOINT = "/datos/checkpoint/extraccion.json"

$script:fallos = 0

function Verificar($nombre, $condicion, $salida) {
    if ($condicion) {
        Write-Host "[PASA]  $nombre" -ForegroundColor Green
    } else {
        Write-Host "[FALLA] $nombre" -ForegroundColor Red
        if ($salida) { Write-Host (($salida -split "`n" | Select-Object -Last 25) -join "`n") }
        $script:fallos++
    }
}

function Extraer([switch]$ConFalla) {
    if ($ConFalla) {
        $salida = docker compose exec -T -e FALLAR_ANTES_DE_PUBLICAR=1 etl-worker python extract.py 2>&1 | Out-String
    } else {
        $salida = docker compose exec -T etl-worker python extract.py 2>&1 | Out-String
    }
    return @{ Salida = $salida; Codigo = $LASTEXITCODE }
}

function TocarCita {
    $SQL_TOCAR_CITA | docker compose exec -T db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -v ON_ERROR_STOP=1' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "No se pudo modificar la cita" }
}

function Listar { docker compose exec -T etl-worker ls $CRUDOS 2>&1 | Out-String }
function LeerCheckpoint { docker compose exec -T etl-worker cat $CHECKPOINT 2>&1 | Out-String }

if (-not (docker compose ps --status running -q etl-worker)) {
    Write-Host "etl-worker no esta arriba. Ejecute: docker compose up --build -d etl-worker"
    exit 1
}

$r = Extraer
Verificar "1. Extraccion inicial" ($r.Codigo -eq 0 -and $r.Salida -match "OK lote_") $r.Salida
if ($script:fallos -gt 0) { exit 1 }

$r = Extraer
Verificar "2. Sin cambios extrae 0 citas" ($r.Salida -match "OK lote_\S+: 0 citas") $r.Salida

TocarCita
$r = Extraer
Verificar "3. Un cambio extrae 1 cita" ($r.Salida -match "OK lote_\S+: 1 citas") $r.Salida

TocarCita
$antes = LeerCheckpoint
$r = Extraer -ConFalla
Verificar "4a. La falla simulada termina con error" ($r.Codigo -ne 0 -and $r.Salida -match "Falla simulada") $r.Salida
Verificar "4b. El checkpoint no avanza" ((LeerCheckpoint) -eq $antes) $null
Verificar "4c. El lote incompleto queda como .tmp" ((Listar) -match "\.tmp") $null

$r = Extraer
Verificar "5a. El reintento recupera la cita" ($r.Salida -match "OK lote_\S+: 1 citas") $r.Salida
Verificar "5b. No quedan archivos .tmp" (-not ((Listar) -match "\.tmp")) $null

if ($script:fallos -eq 0) {
    Write-Host "`nTodo paso." -ForegroundColor Green
    exit 0
}
Write-Host "`n$($script:fallos) verificaciones fallaron." -ForegroundColor Red
exit 1
