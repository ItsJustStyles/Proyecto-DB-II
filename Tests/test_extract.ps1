# Prueba de la extraccion:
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
    $extra = @()
    if ($ConFalla) { $extra = @("-e", "FALLAR_ANTES_DE_PUBLICAR=1") }
    $salida = docker compose --profile etl run --rm --no-deps $extra etl 2>&1 | Out-String
    return @{ Salida = $salida; Codigo = $LASTEXITCODE }
}

function TocarCita {
    $SQL_TOCAR_CITA | docker compose exec -T db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -v ON_ERROR_STOP=1' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "No se pudo modificar la cita" }
}

function Listar { docker compose --profile etl run --rm --no-deps etl ls $CRUDOS | Out-String }
function LeerCheckpoint { docker compose --profile etl run --rm --no-deps etl cat $CHECKPOINT | Out-String }

if (-not (docker compose ps --status running -q db)) {
    Write-Host "La base no esta arriba. Ejecute primero: docker compose up --build -d"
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