# MediCitas

**Plataforma SaaS multi-tenant de gestión de citas médicas — Etapa 1 (OLTP) y Etapa 2 (OLAP)**

Proyecto semestral · Arquitectura e Ingeniería de Datos · Unidad de Ingeniería en Computación, Sede Central Cartago · Tecnológico de Costa Rica
Profesor: Kenneth Obando

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API%20REST-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)
![Keycloak](https://img.shields.io/badge/Keycloak-26.0-4D4D4D?logo=keycloak&logoColor=white)
![Spark](https://img.shields.io/badge/Apache%20Spark-4.3-E25A1C?logo=apachespark&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-2.10-017CEE?logo=apacheairflow&logoColor=white)
![Superset](https://img.shields.io/badge/Superset-6.1-20A7C9?logo=apachesuperset&logoColor=white)
![Hive](https://img.shields.io/badge/Hive%20Metastore-4-FDEE21?logo=apachehive&logoColor=black)
![nginx](https://img.shields.io/badge/nginx-1.27-009639?logo=nginx&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-ready-2496ED?logo=docker&logoColor=white)

## Tabla de contenidos

1. [Descripción general](#1-descripción-general)
2. [La pregunta rectora](#2-la-pregunta-rectora)
3. [Arquitectura](#3-arquitectura)
4. [Stack tecnológico](#4-stack-tecnológico)
5. [Inicio rápido](#5-inicio-rápido)
6. [Configuración](#6-configuración)
7. [Autenticación y usuarios de prueba](#7-autenticación-y-usuarios-de-prueba)
8. [Estructura del repositorio](#8-estructura-del-repositorio)
9. [Documentación](#9-documentación)
10. [Resultados verificables y demostración](#10-resultados-verificables-y-demostración)
11. [Limitaciones conocidas](#11-limitaciones-conocidas)
12. [Equipo](#12-equipo)

---

## 1. Descripción general

MediCitas es un producto que una empresa vende como servicio a muchas clínicas a la vez, de modo que **los datos de cada clínica permanecen estrictamente aislados de los demás**.

La **Etapa 1 (OLTP)** construye el núcleo transaccional: reserva, reprogramación, cancelación, agenda, pacientes, notas clínicas y auditoría sobre PostgreSQL, con autenticación delegada en Keycloak. La **Etapa 2 (OLAP)** añade la plataforma analítica: un ETL incremental en PySpark que extrae del OLTP, transforma y publica un Data Warehouse en Parquet catalogado en Hive Metastore, orquestado por Airflow y consultado desde Apache Superset a través de Spark Thrift Server. Todo el tráfico externo entra por un único gateway nginx.

El dominio clínico se eligió porque sus datos son información personal sensible, lo que convierte la seguridad y la privacidad en requisitos verificables y no en advertencias teóricas. La Etapa 2 conserva esa regla: el ETL **no** extrae pacientes, notas clínicas, datos de contacto ni motivos de cancelación.

### Actores

| Actor | Responsabilidad |
|---|---|
| **Administrador de plataforma** | Pertenece a la empresa que vende el servicio. Da de alta clínicas y **no** accede a datos clínicos de ninguna de ellas. |
| **Administrador de clínica** | Gestiona usuarios, profesionales y el catálogo de servicios de su clínica. Es el único que consulta la bitácora de auditoría. |
| **Recepción** | Registra pacientes y opera la agenda: reserva, reprograma, cancela y registra el desenlace de las citas. |
| **Profesional de salud** | Consulta su propia agenda y redacta la nota clínica de las citas que atendió. |
| **Analista de datos (clínica)** | Consulta los indicadores operativos en Superset; ve solo las filas de su clínica por Row-Level Security. |

> El paciente **no** es usuario del sistema: lo atiende recepción.

### Alcance funcional

- Etapa 1: alta de clínicas, usuarios, servicios y profesionales (RF1–RF4); horarios, bloqueos y disponibilidad (RF5–RF8); ciclo de vida de la cita (RF9–RF13); pacientes, historial y notas (RF14–RF16); identidad, permisos y auditoría (RF17–RF19); agenda y conteo (RF20–RF21).
- Etapa 2: extracción incremental (`cambio_seq`), transformación y cuarentena, dimensiones con clave sustitutas estables, `fact_cita` particionada por mes, publicación atómica con respaldo y *gate* de consultas, catálogo Hive, cuatro indicadores y la marca de última carga en Superset, RLS por clínica y orquestación diaria en Airflow (E2-1–E2-12).

---

## 2. La pregunta rectora

### 2.1 Etapa 1: la carrera por el último espacio

> *Dos recepcionistas reservan el último espacio de la agenda exactamente al mismo tiempo. ¿Qué hace el sistema, por qué, y cómo se demuestra?*

**Qué hace.** Exactamente una reserva es concedida (`201`); la otra recibe `409 ESPACIO_TOMADO`. Nunca hay dos citas vigentes solapadas para un profesional.

**Por qué.** La decisión la toma el motor de base de datos, no la aplicación. La tabla `cita` declara una *exclusion constraint* sobre `(profesional_id, tstzrange(inicio, fin))` restringida a citas vigentes (`estado_id = 1`). Cuando dos transacciones intentan insertar intervalos solapados, la segunda espera al *commit* de la primera y recibe `exclusion_violation` (SQLSTATE `23P01`), que la API traduce a `409 ESPACIO_TOMADO`. No existe un `SELECT` previo "para verificar": esa comprobación sería en sí misma una condición de carrera.

**Cómo se demuestra.** Con una prueba automatizada de carrera con dos clientes concurrentes que compiten por el último espacio y producen exactamente una reserva concedida ([§15](docs/testing/README.md#15-pruebas)).

### 2.2 Etapa 2: del OLTP al indicador sin duplicar, perder ni interrumpir

> *¿Cómo llega cada cita del OLTP exactamente una vez a cada indicador, con su versión vigente, sin duplicarse ni perderse, y sin que una carga en curso sirva resultados parciales?*

**Qué hace.** El ETL extrae solo las citas cuyo `cambio_seq` supera el punto de control; deduplica por `(clinica_id, cita_id)` conservando `version` y `cambio_seq` más altos; reconstruye únicamente las particiones mensuales afectadas; y publica dimensiones y particiones con respaldo previo y un *gate* que deshabilita las consultas mientras la publicación está en curso o fallida.

**Por qué.** `cambio_seq` es una secuencia monótona que un trigger actualiza en cada `INSERT`/`UPDATE` de `cita`; el *checkpoint* solo avanza después de publicar el lote. La deduplicación por versión impide que una versión antigua revertir un estado más reciente, y el *gate* (`etl_estado_publicacion`) impide que Superset lea un warehouse a medio escribir.

**Cómo se demuestra.** Con las pruebas de extracción incremental, pipeline completo, indicadores y conciliación en Superset ([§15](docs/testing/README.md#15-pruebas)), y con el análisis de rendimiento de la variante optimizada ([`docs/testing/rendimiento.md`](docs/testing/rendimiento.md)).

---

## 3. Arquitectura

La plataforma completa (OLTP + analítica) se documenta en [`docs/architecture.md`](docs/architecture.md): diagrama de servicios, flujo de datos, puertos, volúmenes y orden de arranque. El resumen:

| Capa | Componentes | Responsabilidad |
|---|---|---|
| Entrada | `gateway` (nginx) | Único puerto público (`80`); enruta API, Superset, Keycloak y estáticos. |
| Transaccional | `app` (FastAPI), `db` (PostgreSQL 16), `redis` | Dominio, RLS y caché de disponibilidad. |
| Identidad | `keycloak` 26 (OIDC) | Emite y firma tokens; grupos para Superset. |
| Analítica | `etl-worker` (PySpark), `airflow` | Extrae, transforma y publica el warehouse. |
| Catálogo y consulta | `metastore_db`, `hive_metastore`, `spark-thrift-server` | Catálogo Hive y endpoint JDBC/ODBC. |
| BI | `superset_db`, `superset_init`, `superset_bootstrap`, `superset` | Dashboard, RLS por clínica y usuarios OIDC. |

---

## 4. Stack tecnológico

| Capa | Tecnología | Notas |
|---|---|---|
| Lenguaje y *framework* | Python 3.12 · FastAPI · Uvicorn | API asíncrona con documentación OpenAPI automática |
| Acceso a datos | `psycopg` 3 + `psycopg_pool` | SQL parametrizado, sin ORM; el *pool* es compartido por todas las clínicas |
| Base de datos OLTP | PostgreSQL 16 | `btree_gist` para las *exclusion constraints*; RLS en `V3__rls.sql` |
| Migraciones | Flyway | `V1` esquema, `V2` semillas (`seeds/dev` y `seeds/test`), `V3` RLS, `V4` ETL |
| Identidad | Keycloak 26 (OIDC) | Validación local con `PyJWT` contra JWKS; grupos para Superset |
| Caché | Redis 7 | Disponibilidad con invalidación por versión |
| ETL | PySpark 4.3 (`medicitas-analytics:4.3.0`) | Extracción JDBC, transformación, cuarentena y publicación Parquet |
| Orquestación | Apache Airflow 2.10.3 | `medicitas_etl_diario`, ejecución diaria y parámetros de reproceso |
| Catálogo | Hive Metastore 4 | Base de metadatos en PostgreSQL (`metastore_db`) |
| Consulta | Spark Thrift Server | JDBC/ODBC en `127.0.0.1:10000`, `auth=NONE` local |
| BI | Apache Superset 6.1 | OIDC, RLS por clínica, `NullCache` y SQL Lab restringido |
| Gateway | nginx 1.27 | Prefijo `/superset/` y proxy de Keycloak |
| Orquestación de contenedores | Docker + Docker Compose | Un solo comando levanta la pila |

---

## 5. Inicio rápido

### Requisitos previos

- [Docker](https://docs.docker.com/get-docker/) 24 o superior con Docker Compose v2.
- Puertos libres en el host: `80` (gateway), `5433` (PostgreSQL), `6380` (Redis), `8082` (Airflow) y `10000` (Spark Thrift, solo *loopback*).
- Recursos de la máquina usados para las mediciones de la Etapa 2: `[COMPLETAR: CPU, RAM y disco del equipo donde se ejecutaron las pruebas]`.

Versiones fijadas por el repositorio: PostgreSQL 16, Redis 7, Keycloak 26.0, Airflow 2.10.3, Hive Metastore 4, Superset 6.1, PySpark 4.3, nginx 1.27.

### Pasos

```bash
# 1. Clonar el repositorio
git clone <URL-DEL-REPOSITORIO>
cd Proyecto-DB-II

# 2. Crear el archivo de entorno a partir de la plantilla
cp .env.example .env          # en PowerShell: Copy-Item .env.example .env

# 3. Levantar la plataforma completa
docker compose up --build -d

# 4. Esperar a que los servicios estén sanos (metastore y Spark tardan)
docker compose ps
```

Las migraciones de Flyway crean el esquema y cargan los datos semilla de desarrollo (`database/seeds/dev/V2__seed.sql`): dos clínicas con usuarios, profesionales, servicios, horarios, pacientes y citas en todos los estados. No se requieren pasos manuales adicionales.

### Carga inicial del warehouse

`warehouse_init` crea la base y las tablas externas vacías para que Superset pueda importar sus datasets. Para poblarlas:

**Opción A — Airflow (recomendada).** Abrir <http://localhost:8082> (`admin` / `admin` por defecto), activar y disparar el DAG `medicitas_etl_diario`. El orden es `preparar_reproceso → extract_oltp → transform_spark → validate_staging → load_warehouse → registrar_auditoria`.

**Opción B — línea de comandos.** Ejecuta las tres etapas directamente en el contenedor de analítica:

```bash
docker compose exec etl-worker python run_etl.py
```

La salida termina con `OK <lote>: ...` por cada etapa. En ambos casos el *gate* de consultas queda habilitado al finalizar la publicación.

### Verificar que el sistema está listo

| Recurso | URL |
|---|---|
| Estado de la API (público) | <http://localhost/health> → `{"estado":"ok"}` |
| Documentación interactiva (Swagger UI) | <http://localhost/docs> |
| Especificación OpenAPI | <http://localhost/openapi.json> |
| Superset (dashboard de indicadores) | <http://localhost/superset/> |
| Airflow | <http://localhost:8082> |
| Consola interna de Keycloak | solo por el gateway (`http://localhost/realms/...`); no publica puerto propio |

### Pruebas

La suite completa se ejecuta en dos grupos distintos ([guía de comandos](docs/testing/totalTests.md)):

```powershell
# Analítica y Superset, desde el host con la pila levantada
pip install -r requirements-dev.txt
python -m pytest tests/analytics tests/superset -v

# Backend, dentro de su contenedor de pruebas
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build keycloak redis db_test app_test
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -v
```

### Datos sintéticos de rendimiento (E2-12)

La carga semilla es suficiente para operar y probar el ETL. Para reproducir la medición de rendimiento se genera un conjunto aparte, sin tocar `medicitas_dw`:

```powershell
python scripts/medir_rendimiento.py
```

Por defecto crea `medicitas_perf` con 220 000 citas (semilla `42`) y ejecuta 5 repeticiones por variante. El detalle está en [`docs/testing/rendimiento.md`](docs/testing/rendimiento.md).

### Primera llamada de prueba

Toda la autenticación externa pasa por el gateway. El token se pide al *auth proxy* del backend:

```bash
# Obtener un token como recepción de la Clínica Demo Norte
TOKEN=$(curl -s -X POST http://localhost/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"recep1a","password":"Medicitas123!"}' \
  | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# Listar los servicios de su clínica
curl -s http://localhost/api/v1/servicios -H "Authorization: Bearer $TOKEN"
```

`POST /api/v1/auth/refresh` renueva el token con el `refresh_token` sin volver a enviar la contraseña.

### Detener, reiniciar y limpiar

```bash
docker compose down            # detiene los servicios y conserva los datos
docker compose up -d           # reinicia conservando volúmenes (OLTP, /datos y catálogo)
docker compose down -v         # además elimina todos los volúmenes (estado limpio)
```

Tras `down -v`, el siguiente `docker compose up` vuelve a crear el esquema, los datos semilla y un warehouse vacío; hay que repetir la carga inicial.

---

## 6. Configuración

Todas las variables se definen en `.env` (copia de `.env.example`). El archivo `.env` está en `.gitignore` y no debe versionarse.

| Variable | Valor por defecto | Descripción |
|---|---|---|
| `DB_USER` / `DB_PASSWORD` | `MediCitas` / `MediCitas123` | Superusuario de PostgreSQL (solo para administración local) |
| `MEDICITAS_APP_PASSWORD` | `medicitas_app2026` | Contraseña del *login* `medicitas_app` que usa la API |
| `DB_NAME` | `MediCitas` | Nombre de la base transaccional |
| `DB_PORT` | `5432` | Puerto interno de PostgreSQL (se publica como `5433`) |
| `DB_POOL_MAX` / `MAX_RETRIES` | `20` / `3` | Tamaño del *pool* y reintentos ante *deadlock* |
| `REDIS_URL` | `redis://redis:6379/0` | URL de Redis dentro de la red de Compose |
| `CACHE_TTL_SECONDS` / `SLOT_STEP_MIN` | `300` / `15` | TTL de limpieza de la caché y granularidad de espacios |
| `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` | `admin` / `admin123` | Administrador de la consola de Keycloak |
| `KEYCLOAK_REALM` / `KEYCLOAK_CLIENT_ID` | `medicitas` / `medicitas-api` | *Realm* y *client* OIDC de la API |
| `KEYCLOAK_PUBLIC_URL` | `http://localhost` | URL pública que define el emisor (`iss`) de los tokens |
| `OIDC_ISSUER` / `OIDC_JWKS_URL` / `OIDC_CLIENT_ID` | `http://localhost/realms/medicitas` / `http://keycloak:8080/.../certs` / `medicitas-api` | Validación del token en la API |
| `GATEWAY_PORT` / `APP_REPLICAS` | `80` / `1` | Puerto público del gateway y réplicas de la API |
| `SUPERSET_APP_ROOT` / `SUPERSET_PUBLIC_URL` | `/superset` / `http://localhost/superset` | Prefijo y URL pública de Superset |
| `SUPERSET_SECRET_KEY` | valor de ejemplo | Firma de sesiones de Superset; **cambiar en producción** |
| `SUPERSET_OIDC_CLIENT_ID` / `SUPERSET_OIDC_CLIENT_SECRET` | `medicitas-superset` / valor de ejemplo | *Client* OIDC de Superset |
| `SUPERSET_DB_USER` / `SUPERSET_DB_PASSWORD` / `SUPERSET_DB_NAME` | `superset` / `Superset123` / `superset` | Base de metadatos de Superset |
| `ETL_DB_PASSWORD` | `claveParaElETL` | Contraseña del rol `medicitas_etl` |
| `AIRFLOW_ADMIN_USER` / `AIRFLOW_ADMIN_PASSWORD` | `admin` / `admin` | Usuario del *standalone* de Airflow |
| `AIRFLOW_SECRET_KEY` / `AIRFLOW_PORT` | valor de ejemplo / `8082` | Firma de Airflow y puerto publicado |
| `METASTORE_USER` / `METASTORE_DB_PASSWORD` / `METASTORE_DB_NAME` | `metastore` / `Metastore123` / `metastore` | Base del catálogo Hive |
| `HIVE_METASTORE_URL` / `DW_DATABASE` | `thrift://hive-metastore:9083` / `medicitas_dw` | Catálogo y nombre del warehouse |
| `SPARK_THRIFT_PORT` | `10000` | Puerto *loopback* del Thrift Server |

> **Aviso.** Las credenciales de `.env.example` son exclusivamente para desarrollo y evaluación local. No deben usarse en ningún entorno real.

---

## 7. Autenticación y usuarios de prueba

La autenticación está **delegada en Keycloak**: la aplicación no implementa inicio de sesión ni emite o firma tokens. Solo valida los que recibe. El cliente los obtiene a través del *auth proxy* (`POST /api/v1/auth/login` y `/refresh`), detallado en [`docs/authentication.md`](docs/authentication.md).

### Cómo se valida un token

1. **Firma, expiración, emisor y *client*.** Se verifica la firma RS256 contra las llaves públicas del proveedor (JWKS), además de `exp`, `iss` y que el claim `azp` sea `medicitas-api`.
2. **La clínica no viene del token ni de la petición.** Se resuelve en la tabla `usuario` a partir del claim `sub`. Así se sostiene el invariante I5: manipular parámetros no cambia la clínica.
3. **El rol efectivo es el de la base**, y el token debe llevar ese mismo rol en `realm_access.roles`; de lo contrario, `403`.
4. **Permiso.** Cada ruta exige un permiso de la [matriz](docs/api.md#12-matriz-de-permisos).

| Situación | Respuesta |
|---|---|
| Sin token, malformado, expirado o con firma inválida | `401 NO_AUTENTICADO` |
| Token válido pero el usuario no está registrado o está inactivo (o su clínica) | `403 USUARIO_NO_REGISTRADO` |
| Token válido sin el rol que tiene el usuario en la base | `403 ROL_NO_AUTORIZADO` |
| Token válido, rol sin permiso para la operación | `403 SIN_PERMISO` |
| Keycloak inalcanzable al validar | `503 PROVEEDOR_NO_DISPONIBLE` |

### Usuarios de prueba

Todos comparten la contraseña **`Medicitas123!`** y se obtienen del *realm* `medicitas` (`infra/keycloak/medicitas-realm.json`).

| Usuario | Rol | Clínica | ¿Cuenta con datos semilla? |
|---|---|---|---|
| `plataforma` | `ADMIN_PLATAFORMA` | — (ninguna) | Sí |
| `admin1` | `ADMIN_CLINICA` | Clínica Demo Norte | Sí |
| `recep1a` | `RECEPCION` | Clínica Demo Norte | Sí |
| `recep1b` | `RECEPCION` | — | No (solo existe en Keycloak) |
| `prof1a` | `PROFESIONAL` (General) | Clínica Demo Norte | Sí |
| `prof1b` | `PROFESIONAL` (Pediatría) | Clínica Demo Norte | Sí |
| `admin2` | `ADMIN_CLINICA` | Clínica Demo Sur | Sí |
| `recep2a` | `RECEPCION` | Clínica Demo Sur | Sí |
| `recep2b` | `RECEPCION` | — | No (solo existe en Keycloak) |
| `prof2a` | `PROFESIONAL` (General) | Clínica Demo Sur | Sí |
| `prof2b` | `PROFESIONAL` | — | No (solo existe en Keycloak) |
| `admin3`, `recep3a`, `recep3b`, `prof3a`, `prof3b` | `ADMIN_CLINICA` / `RECEPCION` / `PROFESIONAL` | Reservados para una tercera clínica | No (sin datos semilla todavía) |

Un usuario que existe en Keycloak pero no en la tabla `usuario` recibe `403 USUARIO_NO_REGISTRADO`: la identidad la da el proveedor, pero la **pertenencia a una clínica** la da la base.

### Acceso a Superset

Superset inicia sesión con OIDC contra el mismo Keycloak y mapea grupos a roles: `medicitas-superset_admin` da `Admin`; `medicitas-superset_clinica_1`, `_2` y `_3` dan `Gamma`, `Base` y `Clinica_N`. Las cuentas de clínica reciben Row-Level Security `clinica_id = N` (y `1 = 0` por defecto), no ven conexiones de base de datos ni pueden usar SQL Lab.

| Usuario de Superset | Grupo de Keycloak | Rol y alcance |
|---|---|---|
| `plataforma` | `medicitas-superset_admin` | `Admin`; ve todas las clínicas |
| `admin1` | `medicitas-superset_clinica_1` | `Gamma`, `Base`, `Clinica_1`; solo clínica 1 |
| `admin2` | `medicitas-superset_clinica_2` | `Gamma`, `Base`, `Clinica_2`; solo clínica 2 |

La clínica 3 existe en el *realm*, en el mapeo de roles y en las reglas RLS, pero **no tiene usuario de Superset ni datos**. Se activa creando su cuenta y cargando datos en el OLTP. Detalle en [`docs/analytics/seguridad.md`](docs/analytics/seguridad.md).

---

## 8. Estructura del repositorio

```text
Proyecto-DB-II/
├── backend/        # API OLTP (FastAPI): app/ (routers, db, tenancy), Dockerfile, requirements
├── analytics/      # ETL PySpark: etl/ (extract, transform, load, run_etl), dags/, sql/indicadores/
│                   # y bin/start-thrift-server.sh
├── database/       # migrations/ (V1, V3, V4) y seeds/ (dev y test) para Flyway
├── infra/          # hive/, superset/ (config, bootstrap, assets), keycloak/ (realm), nginx/ (gateway)
├── tests/          # backend/ (unit, integration), analytics/, superset/ y utils/
├── scripts/        # get_token.py (API) y medir_rendimiento.py (E2-12)
├── docs/           # toda la documentación
├── docker-compose.yml        # pila completa (OLTP + analítica + BI)
├── docker-compose.test.yml   # db_test, flyway_test, app_test
├── pytest.ini                # testpaths y marcas
├── requirements-dev.txt      # pytest y requests para pruebas del host
└── .env.example
```

---

## 9. Documentación

| Tema | Archivo |
|---|---|
| Arquitectura y stack | [`docs/architecture.md`](docs/architecture.md) |
| Modelo de datos | [`docs/database/model.md`](docs/database/model.md) y [`docs/database/data-dictionary.md`](docs/database/data-dictionary.md) |
| Decisiones de diseño | [`docs/decisions/design-decisions.md`](docs/decisions/design-decisions.md) y [`docs/decisions/0001-multi-tenancy.md`](docs/decisions/0001-multi-tenancy.md) |
| Contrato de la API y permisos | [`docs/api.md`](docs/api.md) |
| Autenticación y tokens | [`docs/authentication.md`](docs/authentication.md) |
| Requisitos, invariantes y criterios | [`docs/traceability.md`](docs/traceability.md) |
| Pruebas (backend, analítica y Superset) | [`docs/testing/README.md`](docs/testing/README.md) y [`docs/testing/totalTests.md`](docs/testing/totalTests.md) |
| Extracción del OLTP | [`docs/analytics/etl-extract.md`](docs/analytics/etl-extract.md) |
| Transformación y cuarentena | [`docs/analytics/etl-transform.md`](docs/analytics/etl-transform.md) |
| Carga y publicación | [`docs/analytics/etl-load.md`](docs/analytics/etl-load.md) |
| Orquestación en Airflow | [`docs/analytics/dag.md`](docs/analytics/dag.md) |
| Modelo del warehouse | [`docs/analytics/warehouse.md`](docs/analytics/warehouse.md) |
| Indicadores y dashboard | [`docs/analytics/indicadores.md`](docs/analytics/indicadores.md) |
| Seguridad y privacidad analítica | [`docs/analytics/seguridad.md`](docs/analytics/seguridad.md) |
| Rendimiento Spark (E2-12) | [`docs/testing/rendimiento.md`](docs/testing/rendimiento.md) |
| Enunciados | [`docs/assignments/`](docs/assignments/) |
| Video de la demostración (Etapa 1) | [`docs/demos/etapa1.md`](docs/demos/etapa1.md) |
| Uso de inteligencia artificial | [`docs/ai-usage.md`](docs/ai-usage.md) |

---

## 10. Resultados verificables y demostración

| Resultado | Evidencia |
|---|---|
| Suite completa: 157 pruebas (96 backend, 32 analítica, 29 Superset) | [`docs/testing/totalTests.md`](docs/testing/totalTests.md) |
| Backend: 96 aprobadas | [`docs/testing/README.md`](docs/testing/README.md#153-resultados-de-la-ejecución) |
| Analítica: 32 aprobadas; Superset: 29 aprobadas | [`docs/testing/README.md`](docs/testing/README.md#1511-pruebas-de-analítica-y-superset) |
| E2-12: variante optimizada 396.76 ms frente a 494.34 ms de la línea base (−19.74 % en promedio; mediana 462.37 → 336.02 ms) sobre 220 000 citas y 5 repeticiones | [`docs/testing/rendimiento.md`](docs/testing/rendimiento.md) y [`docs/evidence/`](docs/evidence/) |
| Indicadores conciliados entre el warehouse y Superset sin caché obsoleta | [`docs/testing/indicadores.md`](docs/testing/indicadores.md) |
| Aislamiento por clínica en Superset (RLS, SQL Lab bloqueado, sin PII) | [`docs/testing/seguridad-superset.md`](docs/testing/seguridad-superset.md) |

Video de la demostración de la Etapa 2: `[COMPLETAR: enlace al video]`.

---

## 11. Limitaciones conocidas

Se documentan de forma explícita para que las decisiones y sus consecuencias sean transparentes.

| Tema | Situación | Mitigación / siguiente paso |
|---|---|---|
| **Aislamiento multi-tenant** | La aplicación filtra por `clinica_id` y, además, PostgreSQL aplica RLS (`V3__rls.sql`). El rol base `medicitas_app` tiene `BYPASSRLS` para resolver la identidad antes del `SET LOCAL ROLE`; los roles de negocio sí quedan sujetos a las políticas. | Guarda en `Tx`, claves foráneas compuestas, roles de BD y pruebas de fuga ([§10.1](docs/decisions/design-decisions.md#101-multi-tenancy-tabla-compartida-con-columna-discriminadora)). |
| **"Solo los propios" del profesional** | RLS separa clínicas, pero no distingue filas propias dentro de una clínica; esa restricción vive en la capa de acceso (`exigir_profesional_propio`, `mi_profesional_id`). | Pruebas de permisos por rol; evaluar una política RLS por profesional. |
| **Consultas analíticas sin prueba de reprogramación ni duplicados intra-lote** | No hay prueba automatizada de que el ETL reproduzca `cita_origen_id` en una reprogramación ni de que descarte dos filas de la misma cita dentro de un mismo lote. | `[COMPLETAR: prueba de CA2/CA3 pendiente]`; la deduplicación existe en `transform.py` pero no se ejerce con un caso de dos versiones en el mismo lote. |
| **Reversión de versión antigua** | La prueba de CA5 cubre la publicación por partición, pero no un escenario en que una versión antigua llegue después de una nueva. | `[COMPLETAR: prueba de CA5 pendiente]`; el código ordena por `version` y `cambio_seq` descendente. |
| **Ventana de recuperación de publicación** | Si el proceso muere entre el respaldo y la escritura del *gate*, el warehouse queda bloqueado hasta que una nueva ejecución de `load.py` restaure el respaldo. No hay recuperación automática por un watchdog externo. | [`etl-load.md`](docs/analytics/etl-load.md#recuperación); mantener el *gate* y ejecutar la carga de nuevo. |
| **Thrift Server sin autenticación** | `auth=NONE` y publicado solo en `127.0.0.1:10000` para evaluación local. Cualquier cliente con acceso al host puede consultar el warehouse y saltarse el RLS de Superset. | No exponerlo fuera del equipo; en producción, Kerberos/LDAP y firewall. |
| **Orquestación con el socket de Docker** | Airflow usa `SequentialExecutor`, el socket `/var/run/docker.sock` y el nombre fijo `medicitas_etl_runner` para ejecutar `docker exec`. | Aceptable en local; en producción, un ejecutor de Airflow o Kubernetes con imágenes propias. |
| **Credenciales de desarrollo** | `.env.example` y el *realm* usan contraseñas de ejemplo; Keycloak corre en `start-dev` con `sslRequired: none`; el gateway habla HTTP. | Cifrado en tránsito y endurecimiento del despliegue corresponden a producción. |
| **Tercera clínica** | El *realm*, el mapeo de Superset y las reglas RLS incluyen la clínica 3, pero no tiene usuario de Superset ni datos semilla. | Crear la cuenta OIDC y cargar datos en el OLTP. |
| **Flujo de autenticación** | El *client* `medicitas-api` habilita *Direct Access Grant* para demostrar la API por línea de comandos. | En producción se usaría el flujo de código de autorización con PKCE. |
| **Imagen de Flyway** | Se usa la etiqueta `latest`. | Fijar una versión para reproducibilidad. |
| **Datos semilla** | Contienen dos clínicas (Norte y Sur) y citas relativas a `CURRENT_DATE`. | _Pendiente: añadir la tercera clínica al *seed*._ |
| **Alcance de la Etapa 1** | Sin interfaz gráfica para la operación clínica y sin pruebas de carga del OLTP. | La Etapa 2 añade analítica, no una UI de negocio. |

---

## 12. Equipo

| Integrante | Carnet |
|---|---|
| _Justin Lacayo Picado_ | _2025088308_ |
| _Gabriel Solano Salazar_ | _2025077266_ |
