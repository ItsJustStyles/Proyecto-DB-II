# MediCitas

**Plataforma SaaS multi-tenant de gestión de citas médicas — Etapa 1 (OLTP)**

Proyecto semestral · Arquitectura e Ingeniería de Datos · Unidad de Ingeniería en Computación, Sede Central Cartago · Tecnológico de Costa Rica
Profesor: Kenneth Obando

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API%20REST-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)
![Keycloak](https://img.shields.io/badge/Keycloak-26.0-4D4D4D?logo=keycloak&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-ready-2496ED?logo=docker&logoColor=white)

## Tabla de contenidos

1. [Descripción general](#1-descripción-general)
2. [La pregunta rectora](#2-la-pregunta-rectora)
3. [Inicio rápido](#5-inicio-rápido)
4. [Configuración](#6-configuración)
5. [Autenticación y usuarios de prueba](#7-autenticación-y-usuarios-de-prueba)
6. [Estructura del repositorio](#8-estructura-del-repositorio)
7. [Documentación](#documentación)
8. [Limitaciones conocidas](#16-limitaciones-conocidas)
9. [Equipo](#18-equipo)

---

## 1. Descripción general

MediCitas es un producto que una empresa vende como servicio a muchas clínicas a la vez, de modo que **los datos de cada clínica permanecen estrictamente aislados de los demás**. Esta primera etapa construye el núcleo transaccional (OLTP); la Etapa 2 lo convertirá en una plataforma analítica distribuida.

El dominio clínico se eligió porque sus datos son información personal sensible, lo que convierte la seguridad y la privacidad en requisitos verificables y no en advertencias teóricas.

### Actores

| Actor | Responsabilidad |
|---|---|
| **Administrador de plataforma** | Pertenece a la empresa que vende el servicio. Da de alta clínicas y **no** accede a datos clínicos de ninguna de ellas. |
| **Administrador de clínica** | Gestiona usuarios, profesionales y el catálogo de servicios de su clínica. Es el único que consulta la bitácora de auditoría. |
| **Recepción** | Registra pacientes y opera la agenda: reserva, reprograma, cancela y registra el desenlace de las citas. |
| **Profesional de salud** | Consulta su propia agenda y redacta la nota clínica de las citas que atendió. |

> El paciente **no** es usuario del sistema en esta etapa: lo atiende recepción.

### Alcance funcional

- Alta de clínicas, usuarios, servicios y profesionales (RF1–RF4).
- Horarios semanales, bloqueos de agenda y cálculo de disponibilidad (RF5–RF8).
- Ciclo de vida completo de la cita: reservar, reprogramar, cancelar y registrar desenlace (RF9–RF13).
- Pacientes, historial y notas clínicas (RF14–RF16).
- Autenticación delegada, autorización por rol y bitácora de auditoría *append-only* (RF17–RF19).
- Agenda del día y conteo de citas por estado (RF20–RF21).

---

## 2. La pregunta rectora

> *Dos recepcionistas reservan el último espacio de la agenda exactamente al mismo tiempo. ¿Qué hace el sistema, por qué, y cómo se demuestra?*

**Qué hace.** Exactamente una reserva es concedida (`201`); la otra recibe `409 ESPACIO_TOMADO`. Nunca hay dos citas vigentes solapadas para un profesional.

**Por qué.** La decisión la toma el motor de base de datos, no la aplicación. La tabla `cita` declara una *exclusion constraint* sobre `(profesional_id, tstzrange(inicio, fin))` restringida a citas vigentes (`estado_id = 1`). Cuando dos transacciones intentan insertar intervalos solapados, la segunda espera al *commit* de la primera y recibe `exclusion_violation` (SQLSTATE `23P01`), que la API traduce a `409 ESPACIO_TOMADO`. No existe un `SELECT` previo "para verificar": esa comprobación sería en sí misma una condición de carrera.

**Cómo se demuestra.** Mediante una prueba automatizada de carrera con dos clientes concurrentes que compiten por el último espacio y producen exactamente una reserva concedida. Ver [§14 Pruebas](docs/testing/README.md#15-pruebas).

---

## 5. Inicio rápido

### Requisitos previos

- [Docker](https://docs.docker.com/get-docker/) 24 o superior con Docker Compose v2.
- Puertos libres en el host: `8000`, `8080`, `5433` y `6380`.

### Pasos

```bash
# 1. Clonar el repositorio
git clone <URL-DEL-REPOSITORIO>
cd Proyecto-DB-II

# 2. Crear el archivo de entorno a partir de la plantilla
cp .env.example .env          # en PowerShell: Copy-Item .env.example .env

# 3. Levantar todo el sistema
docker compose up
```

No se requieren pasos manuales adicionales: el esquema queda creado, los datos semilla cargados y el *realm* de Keycloak configurado con sus roles y usuarios de prueba.

### Verificar que el sistema está listo

| Recurso | URL |
|---|---|
| Estado de la API (público) | <http://localhost:8000/health> → `{"estado":"ok"}` |
| Documentación interactiva (Swagger UI) | <http://localhost:8000/docs> |
| Especificación OpenAPI | <http://localhost:8000/openapi.json> |
| Consola de Keycloak | <http://localhost:8080> (`admin` / `admin123`, valores del `.env`) |

> La primera vez, Keycloak puede tardar unos segundos en importar el *realm*; la API responde de inmediato, pero los tokens solo se pueden pedir cuando Keycloak termina de arrancar.

### Detener y reiniciar desde cero

```bash
docker compose down            # detiene los servicios y conserva los datos
docker compose down -v         # además elimina el volumen de PostgreSQL (estado limpio)
```

Tras `down -v`, el siguiente `docker compose up` vuelve a crear el esquema y a cargar los datos semilla.

### Primera llamada de prueba

```bash
# Obtener un token como administrador de la Clínica Demo Norte
TOKEN=$(curl -s -X POST \
  http://localhost:8080/realms/medicitas/protocol/openid-connect/token \
  -d grant_type=password \
  -d client_id=medicitas-api \
  -d username=admin1 \
  -d 'password=Medicitas123!' | python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# Listar los servicios de su clínica
curl -s http://localhost:8000/api/v1/servicios -H "Authorization: Bearer $TOKEN"
```

---

## 6. Configuración

Todas las variables se definen en `.env` (copia de `.env.example`). El archivo `.env` está en `.gitignore` y no debe versionarse.

| Variable | Valor por defecto | Descripción |
|---|---|---|
| `DB_USER` | `MediCitas` | Usuario de PostgreSQL |
| `DB_PASSWORD` | `MediCitas123` | Contraseña de PostgreSQL |
| `DB_NAME` | `MediCitas` | Nombre de la base de datos |
| `DB_POOL_MAX` | `20` | Tamaño máximo del *pool* de conexiones |
| `MAX_RETRIES` | `3` | Reintentos ante *deadlock* (`40P01`) o fallo de serialización (`40001`) |
| `REDIS_URL` | `redis://redis:6379/0` | URL de Redis dentro de la red de Compose |
| `CACHE_TTL_SECONDS` | `300` | TTL de las entradas de caché (solo limpia llaves huérfanas; no es el mecanismo de invalidación) |
| `SLOT_STEP_MIN` | `15` | Granularidad, en minutos, con la que se generan los espacios disponibles |
| `KEYCLOAK_ADMIN` | `admin` | Administrador de la consola de Keycloak |
| `KEYCLOAK_ADMIN_PASSWORD` | `admin123` | Contraseña de la consola de Keycloak |
| `KEYCLOAK_REALM` | `medicitas` | Nombre del *realm* |
| `KEYCLOAK_CLIENT_ID` | `medicitas-api` | *Client* OIDC de la aplicación |
| `KEYCLOAK_PUBLIC_URL` | `http://localhost:8080` | URL pública de Keycloak; define el emisor (`iss`) de los tokens |
| `KEYCLOAK_PORT` | `8080` (opcional) | Puerto publicado de Keycloak |
| `OIDC_ISSUER` | `http://localhost:8080/realms/medicitas` | Emisor esperado en los tokens |
| `OIDC_JWKS_URL` | `http://keycloak:8080/realms/medicitas/protocol/openid-connect/certs` | Llaves públicas, consultadas por nombre de servicio dentro de la red |
| `OIDC_CLIENT_ID` | `medicitas-api` | Valor esperado del claim `azp` |

> **Aviso.** Las credenciales de `.env.example` son exclusivamente para desarrollo y evaluación local. No deben usarse en ningún entorno real.

---

## 7. Autenticación y usuarios de prueba

La autenticación está **delegada en Keycloak**: la aplicación no implementa inicio de sesión ni emite o firma tokens. Solo valida los que recibe.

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

Todos comparten la contraseña **`Medicitas123!`** y se obtienen del *realm* `medicitas` (archivo `infra/keycloak/medicitas-realm.json`).

| Usuario | Rol | Clínica | ¿Cuenta con datos semilla? |
|---|---|---|---|
| `plataforma` | `ADMIN_PLATAFORMA` | — (ninguna) | Sí |
| `admin1` | `ADMIN_CLINICA` | Clínica Demo Norte | Sí |
| `recep1a` | `RECEPCION` | Clínica Demo Norte | Sí |
| `recep1b` | `RECEPCION` | — | No (solo existe en Keycloak; sin registro en la base) |
| `prof1a` | `PROFESIONAL` (General) | Clínica Demo Norte | Sí |
| `prof1b` | `PROFESIONAL` (Pediatría) | Clínica Demo Norte | Sí |
| `admin2` | `ADMIN_CLINICA` | Clínica Demo Sur | Sí |
| `recep2a` | `RECEPCION` | Clínica Demo Sur | Sí |
| `recep2b` | `RECEPCION` | — | No (solo existe en Keycloak; sin registro en la base) |
| `prof2a` | `PROFESIONAL` (General) | Clínica Demo Sur | Sí |
| `prof2b` | `PROFESIONAL` | — | No (solo existe en Keycloak; sin registro en la base) |
| `admin3`, `recep3a`, `recep3b`, `prof3a`, `prof3b` | `ADMIN_CLINICA` / `RECEPCION` / `PROFESIONAL` | Reservados para una tercera clínica | No (sin datos semilla todavía) |

Un usuario que existe en Keycloak pero no en la tabla `usuario` recibe `403 USUARIO_NO_REGISTRADO`: la identidad la da el proveedor, pero la **pertenencia a una clínica** la da la base. El identificador `sub` de cada usuario es fijo (`00000000-0000-4000-8000-0000000000NN`) para que el *seed* pueda referenciarlo.

### Obtener un token

**Bash / curl**

```bash
curl -s -X POST http://localhost:8080/realms/medicitas/protocol/openid-connect/token \
  -d grant_type=password -d client_id=medicitas-api \
  -d username=recep1a -d 'password=Medicitas123!'
```

**PowerShell**

```powershell
function Get-Token($user) {
  (Invoke-RestMethod -Method Post `
    -Uri "http://localhost:8080/realms/medicitas/protocol/openid-connect/token" `
    -Body @{ grant_type="password"; client_id="medicitas-api"; username=$user; password='Medicitas123!' }
  ).access_token
}

$t = Get-Token recep1a
Invoke-RestMethod http://localhost:8000/api/v1/pacientes -Headers @{ Authorization = "Bearer $t" }
```

Los tokens duran 30 minutos. En Swagger UI (`/docs`), el botón **Authorize** acepta el `access_token` obtenido.

---

## 8. Estructura del repositorio

```text
medicitas/
├── backend/        # API OLTP (FastAPI): app/, Dockerfile, requirements
├── analytics/      # ETL (extract, transform, load), consultas de indicadores, Spark Thrift
├── database/       # migrations/ (esquema) y seeds/ (dev y test) para Flyway
├── infra/          # hive/, superset/, keycloak/ (realm), nginx/ (gateway)
├── tests/          # backend/ (unit, integration), analytics/ y superset/
├── docs/           # toda la documentación
├── scripts/        # get_token.py (API) y medir_rendimiento.py (E2-12)
├── docker-compose.yml        # pila completa
├── docker-compose.test.yml   # db_test, flyway_test, app_test
├── pytest.ini
└── .env.example
```

---

## Documentación

| Tema | Archivo |
|---|---|
| Arquitectura y stack | [`docs/architecture.md`](docs/architecture.md) |
| Modelo de datos | [`docs/database/model.md`](docs/database/model.md) y [`docs/database/data-dictionary.md`](docs/database/data-dictionary.md) |
| Decisiones de diseño | [`docs/decisions/design-decisions.md`](docs/decisions/design-decisions.md) y [`docs/decisions/0001-multi-tenancy.md`](docs/decisions/0001-multi-tenancy.md) |
| Contrato de la API y permisos | [`docs/api.md`](docs/api.md) |
| Autenticación y tokens | [`docs/authentication.md`](docs/authentication.md) |
| Requisitos, invariantes y criterios | [`docs/traceability.md`](docs/traceability.md) |
| Pruebas | [`docs/testing/README.md`](docs/testing/README.md) |
| Guías del ETL | [`docs/analytics/`](docs/analytics/) |
| Enunciados | [`docs/assignments/`](docs/assignments/) |
| Video de la demostración (Etapa 1) | [`docs/demos/etapa1.md`](docs/demos/etapa1.md) |
| Uso de inteligencia artificial | [`docs/ai-usage.md`](docs/ai-usage.md) |

---

## 16. Limitaciones conocidas

Se documentan de forma explícita para que las decisiones y sus consecuencias sean transparentes.

| Tema | Situación | Mitigación / siguiente paso |
|---|---|---|
| **Garantía de aislamiento en la aplicación** | Con columna discriminadora, el motor no filtra por sí solo; un error en la capa de acceso afectaría a todas las clínicas. | Guarda en `Tx`, claves foráneas compuestas, roles de BD y pruebas de fuga ([§10.1](docs/decisions/design-decisions.md#101-multi-tenancy-tabla-compartida-con-columna-discriminadora)). |
| **"Solo los propios" del profesional** | Sin RLS, el motor no distingue las filas propias (horarios, bloqueos, citas, notas); la restricción vive en la capa de acceso (`exigir_profesional_propio`, `mi_profesional_id`). | Pruebas de permisos por rol; evaluar RLS para `db_profesional` como refuerzo. |
| **Conexión de la aplicación a la base** | `docker-compose.yml` conecta con `DB_USER` y cambia de rol con `SET LOCAL ROLE`. El *login* `medicitas_app` (`NOINHERIT`) está definido en `V1__init.sql` con una contraseña de marcador. | En un despliegue real, conectar con `medicitas_app`, tomar su contraseña de un secreto y no usar un superusuario para la aplicación. |
| **Credenciales de desarrollo** | `.env.example` y el *realm* usan contraseñas de ejemplo; Keycloak corre en modo `start-dev` con `sslRequired: none`. | Cifrado en tránsito y endurecimiento del despliegue corresponden a la Etapa 2. |
| **Flujo de autenticación** | El *client* `medicitas-api` es público y habilita el *Direct Access Grant* (contraseña) para poder demostrar la API por línea de comandos. | Aceptable para la evaluación; en producción se usaría el flujo de código de autorización con PKCE. |
| **Imagen de Flyway** | Se usa la etiqueta `latest`. | Fijar una versión para reproducibilidad. |
| **Datos semilla** | Contienen dos clínicas (Norte y Sur). El *realm* ya incluye usuarios para una tercera (`admin3`, `recep3a`, …) pero aún sin datos. | _Pendiente: añadir una tercera clínica al *seed*._ |
| **Disponibilidad por rango (RF8)** | Consulta profesional por profesional y día por día; cada combinación se cachea de forma independiente. | Suficiente para el alcance; optimizable en la Etapa 2. |
| **Alcance de la Etapa 1** | Sin interfaz gráfica, sin pruebas de carga, sin almacenes documental y de grafo, sin cifrado en tránsito. | Etapa 2. |

---

## 18. Equipo

| Integrante | Carnet  | 
|---|---|
| _Justin Lacayo Picado_ | _2025088308_ | 
| _Gabriel Solano Salazar_ | _2025077266_ |
