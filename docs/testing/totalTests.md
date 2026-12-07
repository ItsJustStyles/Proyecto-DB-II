# Guía rápida de pruebas: todos los comandos

Comandos para ejecutar la suite completa o cada parte por separado. Todos se
ejecutan desde la raíz del repositorio, en PowerShell.

## 0. Preparación

```powershell
# Solo si falta .env
cp .env.example .env

# Dependencias del host para analítica y Superset (pytest + requests)
pip install -r requirements-dev.txt

# Pila de analítica y Superset
docker compose up -d
docker compose ps     # esperar healthy en metastore_db, hive_metastore, spark-thrift-server, superset
```

Comprobación rápida (no ejecuta nada):

```powershell
python -m pytest --collect-only -q    # 157 tests en total
```

## 1. Analítica (`tests/analytics`)

### Todos (32 tests, ~8 min)

```powershell
python -m pytest tests/analytics -v --durations=10
```

El orden lo fija `tests/analytics/conftest.py` y comparte un solo reinicio de
servicios; no lo ejecutes en paralelo con otras tareas sobre el stack.

### Individuales

```powershell
python -m pytest tests/analytics/test_ca1_instalacion.py -v     #  5 tests, ~53 s
python -m pytest tests/analytics/test_metastore.py -v           #  9 tests, ~76 s
python -m pytest tests/analytics/test_thrift_server.py -v       #  8 tests, ~56 s
python -m pytest tests/analytics/test_extract.py -v             #  8 tests, ~71 s
python -m pytest tests/analytics/test_indicadores.py -v         #  1 test,  ~44 s
python -m pytest tests/analytics/test_pipeline.py -v            #  1 test,  ~152 s
```

### Variantes útiles

```powershell
# Sin reinicios ni Spark (solo lo rápido)
python -m pytest tests/analytics -m "not lento and not destructivo" -v

# Un test concreto
python -m pytest "tests/analytics/test_thrift_server.py::test_5_fact_cita_es_consultable_y_contiene_hechos" -v

# Solo lo que coincide con un texto
python -m pytest tests/analytics -k "metastore" -v
```

## 2. Superset (`tests/superset`)

```powershell
python -m pytest tests/superset/test_superset_seguridad.py -v
```

Esperado: `29 passed` (~20 s); reinicia el contenedor `superset` al final.

## 3. Backend (`tests/backend`)

### Levantar la pila de pruebas

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build keycloak redis db_test app_test
```

- Incluye `keycloak` explícito: `app_test` no depende de él y la integración pide tokens reales.
- `db_test` y `flyway_test` arrancan solos (`flyway_test` aplica las migraciones y el seed de prueba).
- `--build` es necesario si cambió el código o las pruebas: la imagen copia `backend/`, `tests/backend` y `pytest.ini` en tiempo de build.

### Ambas (96 tests, ~30-60 s)

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -v
```

### Solo unitarias (39)

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest tests/backend/unit -v
# Equivalente por marca:
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -m "not integration" -v
```

### Solo integración (57)

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest tests/backend/integration -v
# Equivalente por marca:
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -m integration -v
```

### Un archivo o un test

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest tests/backend/integration/test_carrera.py -v
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest "tests/backend/integration/test_carrera.py::test_dos_recepcionistas_un_solo_espacio" -v
```

### Atajo (opcional)

```powershell
function pytest-app { docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest @args }

pytest-app -v                                   # ambas
pytest-app tests/backend/unit -v                # unitarias
pytest-app tests/backend/integration -v         # integración
pytest-app tests/backend/integration/test_carrera.py -v
```

### Apagar solo lo de pruebas

```powershell
docker compose -f docker-compose.yml -f docker-compose.test.yml rm -sf app_test db_test
```

No uses `docker compose down` en este punto: se lleva también la pila de
analítica/Superset. Y nunca `down -v`.

## 4. Todo de una vez

```powershell
# Host: analítica + Superset
python -m pytest tests/analytics tests/superset -v --durations=10

# Contenedor: backend completo
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -v
```

No ejecutes `python -m pytest` a secas en el host: incluye `tests/backend` y esa
suite necesita su propio contenedor (`app_test`), no la pila de
`docker compose up -d`.

## 5. Marcas disponibles (`pytest.ini`)

| Marca | Qué agrupa |
|---|---|
| `integration` | Backend contra API/Keycloak/Redis/PostgreSQL reales |
| `analytics` | Metastore, Spark, Thrift Server, ETL e indicadores |
| `superset` | Seguridad y aislamiento de Superset |
| `destructivo` | Reinicia servicios o modifica estado compartido |
| `lento` | Tarda minutos (JVM, Spark, reinicios) |

Ejemplos: `-m "not integration"`, `-m "not destructivo"`, `-m "analytics and not lento"`.

## 6. Errores comunes

| Síntoma | Causa / solución |
|---|---|
| `Failed: Servicios no levantados: etl-worker` (o `spark-thrift-server`) | Falta `docker compose up -d` del servicio; no uses `down -v` |
| `No module named pytest` en el host | `pip install -r requirements-dev.txt` |
| `No module named pytest` dentro de `app_test` | Reconstruir la imagen: `docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build app_test` |
| `python` abre la tienda de Windows | Usa `python`, no `python3`; verifica `python -V` |
| Tests de Superset fallan en `19e` | Correr `docker compose run --rm --no-deps superset_bootstrap` para revocar `can_read on Database` de `Gamma` |
| El benchmark no escribe en `docs/evidence/` | OneDrive bloquea la carpeta; usa `--salida-docs "$env:TEMP\perf"` |
| `app_test` no encuentra `tests/backend` | La imagen es vieja: `--build` de nuevo |

Los tiempos son los medidos durante la migración a pytest; los de backend vienen
de la documentación de la suite (31,5 s para 96 pruebas).
