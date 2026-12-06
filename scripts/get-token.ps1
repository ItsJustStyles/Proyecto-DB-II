# Uso: .\scripts\get-token.ps1 -Usuario admin1
# Devuelve el access_token. Requiere la pila arriba (gateway en http://localhost).
param(
    [Parameter(Mandatory = $true)][string]$Usuario,
    [string]$Password = 'Medicitas123!',
    [string]$BaseUrl = 'http://localhost'
)
$body = @{ username = $Usuario; password = $Password } | ConvertTo-Json
(Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/login" -Method Post `
    -ContentType 'application/json' -Body $body).access_token
