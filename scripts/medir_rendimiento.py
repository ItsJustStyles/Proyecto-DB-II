"""Genera el conjunto de rendimiento y mide E2-12 (equivalente a test_rendimiento.ps1).

Uso:
    python scripts/medir_rendimiento.py
    python scripts/medir_rendimiento.py --citas 250000 --semilla 42 --repeticiones 5

No toca el OLTP ni ``medicitas_dw``: generar_datos.py solo recrea
``medicitas_perf`` y el directorio ``/datos/warehouse_perf``.
"""
import argparse
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CONTENEDOR = "medicitas_etl_runner"
GEN_DESTINO = "/opt/etl/perf/generar_datos.py"
CORE_LOCAL = RAIZ / "tests" / "analytics" / "medir_rendimiento.py"
CORE_DESTINO = "/tmp/medir_rendimiento.py"
EVIDENCIAS = "/datos/evidencias"
ARCHIVOS = (
    "e2_12_mediciones_crudas.csv",
    "e2_12_resumen.json",
    "e2_12_planes_ejecucion.txt",
)
TIMEOUT = 7200


def docker(*args):
    return subprocess.run(
        ["docker", *map(str, args)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )


def fallar(mensaje, resultado):
    salida = (resultado.stdout or "") + (resultado.stderr or "")
    raise SystemExit(f"{mensaje}\n{salida[-2000:]}")


def copiar(origen, destino):
    resultado = docker("cp", str(origen), f"{CONTENEDOR}:{destino}")
    if resultado.returncode != 0:
        fallar(f"No se pudo copiar {origen} a {destino}", resultado)


def main():
    parser = argparse.ArgumentParser(description="Benchmark E2-12 sobre medicitas_perf")
    parser.add_argument("--citas", type=int, default=220000)
    parser.add_argument("--semilla", type=int, default=42)
    parser.add_argument("--repeticiones", type=int, default=5)
    parser.add_argument("--salida-docs", default=str(RAIZ / "docs" / "evidence"))
    args = parser.parse_args()

    generar = next(RAIZ.rglob("generar_datos.py"), None)
    if generar is None:
        raise SystemExit("No se encontro generar_datos.py en el repositorio")

    docker("exec", CONTENEDOR, "mkdir", "-p", "/opt/etl/perf")
    copiar(generar, GEN_DESTINO)
    print(f"1. Generando datos ({args.citas} citas, semilla={args.semilla})...")
    r = docker(
        "exec",
        CONTENEDOR,
        "python",
        GEN_DESTINO,
        "--citas",
        args.citas,
        "--semilla",
        args.semilla,
        "--clinicas",
        3,
        "--periodos",
        12,
    )
    if r.returncode != 0:
        fallar("Fallo la generacion de datos", r)

    copiar(CORE_LOCAL, CORE_DESTINO)
    print(f"2. Midiendo rendimiento ({args.repeticiones} repeticiones)...")
    r = docker(
        "exec",
        CONTENEDOR,
        "python",
        CORE_DESTINO,
        "--repeticiones",
        args.repeticiones,
        "--clinica-id",
        1,
        "--anio",
        2026,
        "--salida-dir",
        EVIDENCIAS,
    )
    if r.returncode != 0:
        fallar("Fallo la medicion de rendimiento", r)

    salida = Path(args.salida_docs)
    salida.mkdir(parents=True, exist_ok=True)
    print(f"3. Exportando resultados a {salida}...")
    for nombre in ARCHIVOS:
        r = docker("cp", f"{CONTENEDOR}:{EVIDENCIAS}/{nombre}", str(salida / nombre))
        if r.returncode != 0:
            fallar(f"No se pudo exportar {nombre}", r)

    print(f"Listo. Evidencias guardadas en {salida}")


if __name__ == "__main__":
    sys.exit(main())
