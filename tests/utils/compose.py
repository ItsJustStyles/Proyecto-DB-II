"""Utilidades compartidas para las pruebas que hablan con la pila de Compose.

Todas las llamadas usan listas de argumentos (nunca ``shell=True``), fijan
``MSYS_NO_PATHCONV=1`` para que Git Bash en Windows no reescriba rutas como
``/datos`` y siempre llevan ``timeout`` para que un contenedor colgado no
bloquee la suite.
"""
import os
import subprocess
import time
from pathlib import Path

import pytest

# Raiz del repositorio calculada desde este archivo: tests/utils/compose.py
RAIZ = Path(__file__).resolve().parents[2]
ESPERA_SANA_DEFECTO = 240
TIMEOUT_DEFECTO = 300
SPARK_HOME = None  # se consulta una sola vez por proceso


def _entorno():
    env = dict(os.environ)
    # Evita que Git Bash convierta /datos en C:/.../datos al pasar argumentos.
    env["MSYS_NO_PATHCONV"] = "1"
    return env


def docker(*args, input=None, timeout=TIMEOUT_DEFECTO, check=False):
    """Ejecuta el cliente ``docker`` con una lista de argumentos."""
    return subprocess.run(
        ["docker", *map(str, args)],
        cwd=RAIZ,
        input=input,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=_entorno(),
        check=check,
    )


def compose(*args, input=None, timeout=TIMEOUT_DEFECTO, check=False):
    """Ejecuta ``docker compose`` con una lista de argumentos."""
    return docker("compose", *args, input=input, timeout=timeout, check=check)


def exec_en(servicio, *cmd, input=None, env=None, timeout=TIMEOUT_DEFECTO):
    """``docker compose exec -T [-e K=V] servicio cmd...``."""
    args = ["exec", "-T"]
    for clave, valor in (env or {}).items():
        args += ["-e", f"{clave}={valor}"]
    args.append(servicio)
    args += [str(c) for c in cmd]
    return compose(*args, input=input, timeout=timeout)


def python_en(servicio, codigo, env=None, python="python", timeout=TIMEOUT_DEFECTO):
    """Ejecuta codigo Python por stdin dentro de un contenedor ya levantado."""
    return exec_en(servicio, python, "-", input=codigo, env=env, timeout=timeout)


def servicio_arriba(servicio):
    """Equivalente a ``docker compose ps --status running -q servicio``."""
    r = compose("ps", "--status", "running", "-q", servicio)
    return bool(r.stdout.strip())


def _ids(servicios):
    ids = {}
    for servicio in servicios:
        r = compose("ps", "-q", servicio)
        linea = r.stdout.strip().splitlines()
        ids[servicio] = linea[0] if linea else ""
    return ids


def servicios_sanos(*servicios):
    """Consulta en una sola llamada a ``docker inspect`` la salud de todos."""
    ids = _ids(servicios)
    if not all(ids.values()):
        return {s: False for s in servicios}
    r = docker("inspect", "--format", "{{.State.Health.Status}}", *ids.values())
    estados = r.stdout.strip().splitlines()
    return {
        servicio: i < len(estados) and estados[i].strip() == "healthy"
        for i, servicio in enumerate(ids)
    }


def esperar_sano(*servicios, timeout=ESPERA_SANA_DEFECTO):
    """Sondea cada segundo hasta que todos esten ``healthy`` o venza el plazo."""
    limite = time.monotonic() + timeout
    while True:
        if all(servicios_sanos(*servicios).values()):
            return True
        if time.monotonic() >= limite:
            return False
        time.sleep(1)


def reiniciar(*servicios, timeout=ESPERA_SANA_DEFECTO):
    """Reinicia los servicios y espera a que vuelvan a estar sanos."""
    r = compose("restart", *servicios)
    if r.returncode != 0:
        pytest.fail(f"No se pudieron reiniciar {servicios}: {r.stderr[-800:]}")
    if not esperar_sano(*servicios, timeout=timeout):
        pytest.fail(f"Los servicios {servicios} no volvieron a healthy en {timeout}s")


def psql(servicio, sql, usuario=None, base=None, timeout=TIMEOUT_DEFECTO):
    """Ejecuta SQL por stdin con psql dentro del contenedor."""
    if usuario or base:
        cmd = ["psql"]
        if usuario:
            cmd += ["-U", usuario]
        if base:
            cmd += ["-d", base]
        cmd += ["-tA", "-v", "ON_ERROR_STOP=1"]
        return exec_en(servicio, *cmd, input=sql, timeout=timeout)
    # Contenedor db: las variables se expanden dentro del contenedor.
    return exec_en(
        servicio,
        "sh",
        "-c",
        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -v ON_ERROR_STOP=1',
        input=sql,
        timeout=timeout,
    )


def beeline(sql, reintentos=12, espera=5, timeout=TIMEOUT_DEFECTO):
    """Ejecuta SQL con el cliente Beeline real del contenedor Spark Thrift."""
    global SPARK_HOME
    if SPARK_HOME is None:
        r = exec_en("spark-thrift-server", "printenv", "SPARK_HOME", timeout=timeout)
        SPARK_HOME = (r.stdout.strip().splitlines() or [""])[0]
        if not SPARK_HOME:
            return {"salida": "SPARK_HOME no esta definido en el contenedor", "codigo": 1}

    salida, codigo = "", 1
    for _ in range(reintentos):
        r = exec_en(
            "spark-thrift-server",
            f"{SPARK_HOME}/bin/beeline",
            "--silent=true",
            "--showHeader=false",
            "--outputformat=csv2",
            "-u",
            "jdbc:hive2://localhost:10000/default",
            "-n",
            "spark",
            "-p",
            "spark",
            "-e",
            sql,
            timeout=timeout,
        )
        salida = (r.stdout or "") + (r.stderr or "")
        codigo = r.returncode
        if codigo == 0:
            break
        time.sleep(espera)
    return {"salida": salida, "codigo": codigo}


def requiere_servicios(*servicios):
    """Falla (no omite) si falta un servicio: un skip esconderia un stack caido."""
    faltan = [s for s in servicios if not servicio_arriba(s)]
    if faltan:
        pytest.fail(
            f"Servicios no levantados: {', '.join(faltan)}. "
            f"Levantelos con: docker compose up --build -d {' '.join(faltan)}"
        )
