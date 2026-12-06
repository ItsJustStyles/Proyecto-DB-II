param(
    [int]$Citas = 220000,
    [int]$Semilla = 42,
    [int]$Repeticiones = 5
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent

Write-Host "1. Copiando y ejecutando generar_datos.py ($Citas citas, semilla=$Semilla)..."
$genLocal = Get-ChildItem -Path $repoRoot -Recurse -Filter "generar_datos.py" | Select-Object -First 1 -ExpandProperty FullName
Get-Content -Raw -Encoding utf8 "$genLocal" | docker exec -i medicitas_etl_runner sh -c "cat > /opt/etl/perf/generar_datos.py"
docker exec medicitas_etl_runner python /opt/etl/perf/generar_datos.py --citas $Citas --semilla $Semilla --clinicas 3 --periodos 12

Write-Host "2. Copiando y ejecutando medir_rendimiento.py ($Repeticiones repeticiones por variante)..."
Get-Content -Raw -Encoding utf8 "$PSScriptRoot\medir_rendimiento.py" | docker exec -i medicitas_etl_runner sh -c "cat > /tmp/medir_rendimiento.py"
docker exec medicitas_etl_runner python /tmp/medir_rendimiento.py --repeticiones $Repeticiones --clinica-id 1 --anio 2026 --salida-dir /datos/evidencias

Write-Host "3. Exportando resultados a docs/evidence/..."
$evidenciasDir = Join-Path $repoRoot "docs\evidence"
New-Item -ItemType Directory -Force -Path $evidenciasDir | Out-Null

docker exec medicitas_etl_runner cat /datos/evidencias/e2_12_mediciones_crudas.csv | Set-Content -Encoding utf8 "$evidenciasDir\e2_12_mediciones_crudas.csv"
docker exec medicitas_etl_runner cat /datos/evidencias/e2_12_resumen.json | Set-Content -Encoding utf8 "$evidenciasDir\e2_12_resumen.json"
docker exec medicitas_etl_runner cat /datos/evidencias/e2_12_planes_ejecucion.txt | Set-Content -Encoding utf8 "$evidenciasDir\e2_12_planes_ejecucion.txt"

Write-Host "Listo. Evidencias guardadas en $evidenciasDir"