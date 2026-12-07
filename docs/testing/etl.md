# Prueba de la extracción

Ejecutar desde la raíz del proyecto.

## 1. Levantar

```powershell
docker compose up --build -d
```

El `etl-worker` (contenedor `medicitas_etl_runner`) ya queda levantado con la pila; reconstruirlo solo si cambian `extract.py` o `config.py`: `docker compose up --build -d etl-worker`.

## 2. Correr el test

```powershell
python -m pytest tests/analytics/test_extract.py -v
```

Usar en la base de desarrollo: el test modifica la versión de una cita. No hacer otras operaciones en paralelo.

## Resultado esperado

Cada paso aparece como `PASSED`; si falla, `FAILED` incluye la salida del comando ejecutado.

| Prueba | Verifica |
|---|---|
| 1 | La extracción inicial termina bien |
| 2 | Sin cambios, extrae 0 citas |
| 3 | Con un cambio, extrae 1 cita |
| 4 | Con una falla, el checkpoint no avanza y queda el `.tmp` |
| 5 | El reintento recupera la cita y limpia el `.tmp` |