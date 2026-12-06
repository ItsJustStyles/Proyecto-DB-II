# Prueba de la extracción

Ejecutar desde la raíz del proyecto, en PowerShell.

## 1. Levantar

```powershell
docker compose up --build -d
docker compose --profile etl build etl
```

El segundo comando es necesario porque el `etl` está en un perfil aparte. Repetirlo cada vez que cambien `extract.py` o `config.py`.

## 2. Correr el test

```powershell
powershell -ExecutionPolicy Bypass -File tests\analytics\test_extract.ps1
```

Usar en la base de desarrollo: el test modifica la versión de una cita. No hacer otras operaciones en paralelo.

## Resultado esperado

Cada prueba muestra `[PASA]` o `[FALLA]`, y al final `Todo paso.`

| Prueba | Verifica |
|---|---|
| 1 | La extracción inicial termina bien |
| 2 | Sin cambios, extrae 0 citas |
| 3 | Con un cambio, extrae 1 cita |
| 4 | Con una falla, el checkpoint no avanza y queda el `.tmp` |
| 5 | El reintento recupera la cita y limpia el `.tmp` |