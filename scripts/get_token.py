"""Imprime el access_token de la API de MediCitas (solo urllib, sin dependencias).

Uso:
    python scripts/get_token.py admin1
    python scripts/get_token.py admin1 --password 'Medicitas123!' --base-url http://localhost
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

PASSWORD_DEFECTO = "Medicitas123!"
BASE_URL_DEFECTO = os.environ.get("BASE_URL", "http://localhost")
TIMEOUT = 30


def main():
    parser = argparse.ArgumentParser(description="Obtiene el access_token de la API")
    parser.add_argument("usuario")
    parser.add_argument("--password", default=PASSWORD_DEFECTO)
    parser.add_argument("--base-url", default=BASE_URL_DEFECTO)
    args = parser.parse_args()

    url = args.base_url.rstrip("/") + "/api/v1/auth/login"
    datos = json.dumps(
        {"username": args.usuario, "password": args.password}
    ).encode("utf-8")
    peticion = urllib.request.Request(
        url,
        data=datos,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
            token = json.loads(respuesta.read().decode("utf-8"))["access_token"]
    except (urllib.error.URLError, KeyError, ValueError) as error:
        print(f"No se pudo obtener el token en {url}: {error}", file=sys.stderr)
        return 1

    print(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
