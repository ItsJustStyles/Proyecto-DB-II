# Prueba de seguridad y aislamiento de Superset (CA1 y CA7).
# Ejecutar desde la raiz, con el stack levantado (gateway en http://localhost):
#   powershell -ExecutionPolicy Bypass -File tests\superset\test_superset_seguridad.ps1
#
# Inicia sesion con Keycloak (OIDC) como admin1, admin2 y plataforma y verifica:
# sincronizacion de roles por grupo, RLS por clinica, filtros manipulados, acceso
# directo a datasets, SQL Lab bloqueado, cache sin reutilizacion y persistencia.

$SCRIPT_PY = Join-Path $PSScriptRoot "test_superset_seguridad.py"

if (-not (docker compose ps --status running -q superset)) {
    Write-Host "superset no esta arriba. Ejecute: docker compose up --build -d superset"
    exit 1
}

python $SCRIPT_PY
exit $LASTEXITCODE
