#!/usr/bin/env bash
# Uso: scripts/get-token.sh <usuario> [password]
# Imprime el access_token. Requiere la pila arriba (gateway en http://localhost).
set -euo pipefail
BASE_URL="${BASE_URL:-http://localhost}"
USUARIO="${1:?Uso: get-token.sh <usuario> [password]}"
PASSWORD="${2:-Medicitas123!}"
curl -fsS -X POST "$BASE_URL/api/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"$USUARIO\",\"password\":\"$PASSWORD\"}" \
  | python3 -c 'import sys, json; print(json.load(sys.stdin)["access_token"])'
