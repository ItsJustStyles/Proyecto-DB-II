# Arquitectura y stack

## 3. Arquitectura

```mermaid
flowchart LR
    Cliente["Cliente HTTP<br/>(curl / Swagger UI / Postman)"]

    subgraph Compose["Docker Compose"]
        App["app<br/>FastAPI :8000"]
        KC["keycloak<br/>:8080"]
        Redis[("redis<br/>:6379")]
        PG[("db · PostgreSQL 16<br/>:5432")]
        FW["flyway<br/>(migraciones)"]
    end

    Cliente -- "1. POST /token" --> KC
    Cliente -- "2. Bearer JWT" --> App
    App -- "valida firma (JWKS)" --> KC
    App -- "versiones y caché de disponibilidad" --> Redis
    App -- "SET LOCAL ROLE + transacción" --> PG
    FW -- "V1__init.sql · V2__seed.sql" --> PG
```

### Responsabilidad de cada servicio

| Servicio | Imagen | Rol en el sistema | Puerto en el host |
|---|---|---|---|
| `app` | Construida desde `./backend` (Python 3.12) | API REST de dominio | `8000` |
| `db` | `postgres:16` | Fuente de verdad transaccional | `5433` |
| `redis` | `redis:7-alpine` | Caché de disponibilidad (nunca almacén primario) | `6380` |
| `keycloak` | `quay.io/keycloak/keycloak:26.0` | Proveedor de identidad OIDC (importa el *realm* al arrancar) | `8080` |
| `flyway` | `flyway/flyway:latest` | Aplica las migraciones y termina | — |

Los servicios se comunican entre sí **por su nombre dentro de la red de Compose** (`db`, `redis`, `keycloak`), nunca por direcciones IP fijas.

### Orden de arranque

`db` y `redis` se declaran *healthy* → `flyway` aplica el esquema y los datos semilla → `app` arranca solo cuando `flyway` terminó con éxito.

### Flujo de una petición autenticada

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant A as API (FastAPI)
    participant K as Keycloak
    participant D as PostgreSQL

    C->>K: POST /token (usuario, contraseña)
    K-->>C: access_token (JWT RS256, roles en realm_access)
    C->>A: GET /api/v1/... + Authorization: Bearer <token>
    A->>A: Valida firma (JWKS), exp, iss y azp
    A->>D: Resuelve keycloak_sub → (usuario, clínica, rol)
    A->>A: Compara el rol de la base con el del token (403 si no coincide)
    A->>A: Verifica el permiso en la matriz (403 si falta)
    A->>D: BEGIN · SET LOCAL ROLE db_<rol> · consulta con clinica_id inyectado
    D-->>A: Resultado
    A-->>C: 2xx / 4xx con código de dominio
```

---

## 4. Stack tecnológico

| Capa | Tecnología | Notas |
|---|---|---|
| Lenguaje y *framework* | Python 3.12 · FastAPI · Uvicorn | API asíncrona con documentación OpenAPI automática |
| Acceso a datos | `psycopg` 3 + `psycopg_pool` | SQL parametrizado, sin ORM; el *pool* es compartido por todas las clínicas |
| Base de datos | PostgreSQL 16 | Extensión `btree_gist` para las *exclusion constraints* |
| Migraciones | Flyway | `V1__init.sql` (esquema) y `V2__seed.sql` (datos semilla) |
| Identidad | Keycloak 26 (OIDC) | Validación local con `PyJWT` contra las llaves públicas (JWKS) |
| Caché | Redis 7 | Caché de disponibilidad con invalidación por versión |
| Orquestación | Docker + Docker Compose | Un solo comando levanta todo |
