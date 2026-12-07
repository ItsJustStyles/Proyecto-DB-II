# Arquitectura y stack

## 3. Arquitectura

### 3.1 Vista de la plataforma completa

La Etapa 1 resolvía el ciclo transaccional; la Etapa 2 añade la cadena analítica alrededor de él. El único punto de entrada externo sigue siendo el gateway nginx.

```mermaid
flowchart TB
    Cliente["Cliente HTTP<br/>(Swagger UI / curl / navegador)"]

    subgraph Gateway["Gateway"]
        Nginx["gateway · nginx 1.27<br/>:80"]
    end

    subgraph OLTP["Plano transaccional (Etapa 1)"]
        App["app · FastAPI :8000<br/>(2 réplicas)"]
        PG[("db · PostgreSQL 16<br/>:5432")]
        Redis[("redis · 7<br/>:6379")]
        KC["keycloak · 26.0<br/>:8080"]
        FW["flyway<br/>(migraciones)"]
    end

    subgraph Analytics["Plano analítico (Etapa 2)"]
        ETL["etl-worker · PySpark 4.3<br/>medicitas_etl_runner"]
        AF["airflow · 2.10.3<br/>:8080 (host :8082)"]
        Datos[("etl_datos · /datos<br/>crudos · staging · warehouse")]
    end

    subgraph Catalogo["Catálogo y consulta"]
        MDB[("metastore_db · PostgreSQL 16")]
        HMS["hive_metastore · Hive 4<br/>:9083"]
        Thrift["spark-thrift-server · Spark 4.3<br/>127.0.0.1:10000"]
    end

    subgraph BI["BI"]
        SDB[("superset_db · PostgreSQL 16")]
        SInit["superset_init / superset_bootstrap"]
        Superset["superset · 6.1<br/>/superset"]
    end

    Cliente --> Nginx
    Nginx -- "/api/v1, /docs, /health" --> App
    Nginx -- "/superset/" --> Superset
    Nginx -- "/realms/, /resources/" --> KC
    App -- "SQL parametrizado + RLS" --> PG
    App -- "caché de disponibilidad" --> Redis
    App -- "JWKS / OIDC" --> KC
    FW -- "V1 → V4 + seeds" --> PG

    AF -- "docker exec" --> ETL
    ETL -- "JDBC (cambio_seq)" --> PG
    ETL -- "Parquet" --> Datos
    HMS -- "metadatos" --> MDB
    HMS -- "lee/escribe" --> Datos
    Thrift -- "consulta" --> HMS
    Thrift -- "lee Parquet" --> Datos
    Superset -- "OIDC" --> KC
    Superset -- "catálogo interno" --> SDB
    Superset -- "JDBC (Hive/Thrift)" --> Thrift
    SInit -- "assets, RLS y usuarios" --> SDB
    SInit -- "catálogo" --> Thrift
```

> `app` y `keycloak` no publican puerto propio: solo son alcanzables por la red de Compose o a través de `gateway`. `spark-thrift-server` se enlaza únicamente al *loopback* del host.

### 3.2 Flujo de datos: del OLTP al indicador

```mermaid
flowchart LR
    subgraph Origen["OLTP"]
        Cita[("cita<br/>version · cambio_seq")]
        Dims[("clinica · profesional<br/>servicio · especialidad · estado_cita")]
    end

    subgraph ETL["ETL incremental"]
        Extract["extract.py<br/>JDBC + fn_etl_bloquear_origen()"]
        Crudos[("/datos/crudos/lote_*<br/>JSON + manifiesto")]
        Transform["transform.py<br/>validación · dedup · SCD1"]
        Cuarentena[("/datos/cuarentena/lote_*")]
        Staging[("/datos/staging/lote_*<br/>manifiesto LISTO_PARA_PUBLICAR")]
        Load["load.py<br/>respaldo · publicación · gate"]
    end

    subgraph DW["Data Warehouse"]
        Parquet[("/datos/warehouse<br/>dim_* · fact_cita particionada")]
        Hive[("Hive Metastore<br/>medicitas_dw")]
    end

    subgraph Consumo["Consumo"]
        Thrift["Spark Thrift Server"]
        Superset["Superset<br/>4 indicadores + última carga"]
    end

    Cita -- "cambio_seq > checkpoint" --> Extract
    Dims --> Extract
    Extract --> Crudos
    Crudos --> Transform
    Transform -- "rechazos" --> Cuarentena
    Transform --> Staging
    Staging --> Load
    Load -- "solo particiones afectadas" --> Parquet
    Parquet --> Hive
    Hive --> Thrift
    Thrift --> Superset
```

El detalle de cada etapa está en [`docs/analytics/etl-extract.md`](analytics/etl-extract.md), [`etl-transform.md`](analytics/etl-transform.md) y [`etl-load.md`](analytics/etl-load.md); el modelo resultante, en [`docs/analytics/warehouse.md`](analytics/warehouse.md).

### 3.3 Responsabilidad de cada servicio

| Servicio | Imagen | Rol en el sistema | Puerto en el host |
|---|---|---|---|
| `gateway` | `nginx:1.27-alpine` | Único punto de entrada: enruta API, Superset, Keycloak y estáticos | `80` |
| `app` | Construida desde `./backend` (Python 3.12) | API REST de dominio (2 réplicas por defecto) | — (detrás de `gateway`) |
| `db` | `postgres:16` | Fuente de verdad transaccional | `5433` |
| `redis` | `redis:7-alpine` | Caché de disponibilidad (nunca almacén primario) | `6380` |
| `keycloak` | `quay.io/keycloak/keycloak:26.0` | Proveedor de identidad OIDC (importa el *realm* al arrancar) | — (detrás de `gateway`) |
| `flyway` | `flyway/flyway:latest` | Aplica las migraciones y termina | — |
| `etl-worker` | `medicitas-analytics:4.3.0` (contenedor `medicitas_etl_runner`) | Contenedor de trabajo del ETL PySpark; queda vivo con `tail -f` | — |
| `warehouse_init` | `medicitas-analytics:4.3.0` | Crea `medicitas_dw` y las tablas externas vacías y termina | — |
| `airflow` | `apache/airflow:2.10.3-python3.11` | Orquesta el DAG diario; ejecuta `docker exec` sobre `etl-worker` | `8082` |
| `metastore_db` | `postgres:16` | Base de metadatos del catálogo Hive | — |
| `hive_metastore` | Construida desde `./infra/hive` (Hive 4) | Catálogo del warehouse | — |
| `spark-thrift-server` | `medicitas-analytics:4.3.0` | Endpoint JDBC/ODBC para Superset y otros clientes SQL | `127.0.0.1:10000` |
| `superset_db` | `postgres:16` | Metadatos propios de Superset (usuarios, datasets, RLS) | — |
| `superset_init` | `medicitas-superset:6.1.0` | Migra el esquema interno de Superset y termina | — |
| `superset_bootstrap` | `medicitas-superset:6.1.0` | Importa assets, define RLS y mapea grupos OIDC; termina | — |
| `superset` | `medicitas-superset:6.1.0` | Dashboard de indicadores bajo `/superset` | — (detrás de `gateway`) |

Los servicios se comunican entre sí **por su nombre dentro de la red de Compose** (`db`, `redis`, `keycloak`, `spark-thrift-server`), nunca por direcciones IP fijas. `hive_metastore` publica además el alias `hive-metastore`, que es el que usan `HIVE_METASTORE_URL` y los clientes.

### 3.4 Volúmenes

| Volumen | Montado en | Contenido | ¿Se pierde con `docker compose down -v`? |
|---|---|---|---|
| `MediCitasData` | `db:/var/lib/postgresql/data` | Base OLTP, sus roles, RLS y datos semilla | Sí |
| `etl_datos` | `/datos` en `etl-worker`, `airflow`, `hive_metastore`, `spark-thrift-server` | `crudos/`, `staging/`, `warehouse/`, `cuarentena/`, `checkpoint/` y `logs/` | Sí |
| `metastore_dbdata` | `metastore_db:/var/lib/postgresql/data` | Catálogo Hive (bases, tablas, particiones) | Sí |
| `superset_dbdata` | `superset_db:/var/lib/postgresql/data` | Metadatos de Superset (usuarios, roles, datasets, RLS) | Sí |
| `superset_data` | `superset:/app/superset_home` | Estado local de la instancia de Superset | Sí |

`db_test` usa `tmpfs` y no persiste: cada corrida de pruebas del backend parte de cero.

### 3.5 Orden de arranque

1. `db` y `redis` quedan *healthy* y `metastore_db` también.
2. `flyway` aplica `V1`–`V4` y los datos semilla de `database/seeds/dev/`; luego termina.
3. `app` arranca cuando `flyway` termina con éxito; `etl-worker` también depende de `flyway`.
4. `hive_metastore` espera a `metastore_db`, inicializa su esquema y queda *healthy*.
5. `warehouse_init` espera a `etl-worker` y a `hive_metastore`, crea `medicitas_dw` y sus tablas externas vacías y termina.
6. `spark-thrift-server` espera a `hive_metastore` y abre el endpoint JDBC/ODBC.
7. `superset_db` queda *healthy*; `superset_init` migra su esquema; `superset_bootstrap` importa los assets y define RLS cuando ya existen `warehouse_init` y `spark-thrift-server`; `superset` arranca al terminar el *bootstrap*.
8. `gateway` espera a `app`, `keycloak` y `superset`.
9. `airflow` puede arrancar en paralelo (depende de `etl-worker`), pero el DAG solo tiene sentido cuando el warehouse está catalogado.

### 3.6 Flujo de una petición autenticada

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant G as gateway (nginx)
    participant A as API (FastAPI)
    participant K as Keycloak
    participant D as PostgreSQL

    C->>G: POST /api/v1/auth/login (usuario, contraseña)
    G->>A: proxy interno
    A->>K: POST /token (red de Compose)
    K-->>A: access_token + refresh_token
    A-->>C: tokens
    C->>G: GET /api/v1/... + Authorization: Bearer <token>
    G->>A: proxy interno
    A->>A: Valida firma (JWKS), exp, iss y azp
    A->>D: Resuelve keycloak_sub → (usuario, clínica, rol)
    A->>A: Compara el rol de la base con el del token (403 si no coincide)
    A->>A: Verifica el permiso en la matriz (403 si falta)
    A->>D: BEGIN → SET LOCAL ROLE db_<rol> → consulta con clinica_id inyectado
    D-->>A: Resultado
    A-->>G: 2xx / 4xx con código de dominio
    G-->>C: Respuesta
```

---

## 4. Stack tecnológico

| Capa | Tecnología | Notas |
|---|---|---|
| Lenguaje y *framework* | Python 3.12 · FastAPI · Uvicorn | API asíncrona con documentación OpenAPI automática |
| Acceso a datos OLTP | `psycopg` 3 + `psycopg_pool` | SQL parametrizado, sin ORM; el *pool* es compartido por todas las clínicas |
| Base de datos OLTP | PostgreSQL 16 | Extensión `btree_gist` para las *exclusion constraints*; RLS en `V3__rls.sql` |
| Migraciones | Flyway | `V1` esquema, `V2` semillas (`seeds/dev` y `seeds/test`), `V3` RLS, `V4` ETL |
| Identidad | Keycloak 26.0 (OIDC) | Validación local con `PyJWT` contra JWKS; grupos para Superset |
| Caché | Redis 7 | Caché de disponibilidad con invalidación por versión |
| ETL | PySpark 4.3 (`medicitas-analytics:4.3.0`) | Extracción JDBC, transformación, cuarentena y publicación Parquet |
| Orquestación | Apache Airflow 2.10.3 | `medicitas_etl_diario`; `SequentialExecutor`; usa `docker exec` |
| Catálogo | Hive Metastore 4 | Metadatos en PostgreSQL (`metastore_db`) |
| Consulta | Spark Thrift Server 4.3 | JDBC/ODBC en `127.0.0.1:10000`, `auth=NONE` local |
| BI | Apache Superset 6.1 | OIDC, RLS por clínica, `NullCache` y SQL Lab restringido |
| Gateway | nginx 1.27 | Prefijo `/superset/`, proxy de Keycloak y balanceo de la API |
| Orquestación de contenedores | Docker + Docker Compose | Un solo comando levanta la pila |

Las versiones exactas de las imágenes se fijan en `docker-compose.yml`; el detalle de cada decisión y sus consecuencias está en [`docs/decisions/design-decisions.md`](decisions/design-decisions.md).
