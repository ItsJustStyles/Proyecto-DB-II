# Seguridad y privacidad analítica

La Etapa 2 hereda el aislamiento multi-tenant del OLTP y añade dos superficies nuevas: el ETL y Superset. La regla se mantiene: **cada clínica ve solo sus datos**, y los datos personales sensibles no salen del OLTP.

## 1. Qué datos nunca salen del OLTP

El ETL extrae `cita`, `clinica`, `profesional`, `servicio`, `especialidad` y `estado_cita`. Deliberadamente **no** extrae:

| Dato excluido | Dónde vive | Por qué |
|---|---|---|
| Pacientes (`paciente`) | OLTP | Identifica personas; no hace falta para los indicadores |
| Notas clínicas (`nota_clinica`) | OLTP | Información clínica sensible |
| Datos de contacto (teléfono, correo) | OLTP | PII |
| Motivos de cancelación | OLTP | Texto libre; puede contener datos personales |
| Usuario que canceló / registró el desenlace | OLTP | No es necesario para medir |
| Bitácora de auditoría | OLTP | Metadatos de acceso, no de atención |

Sí se incluyen nombres de clínica y de profesional, porque los indicadores operativos los necesitan para agrupar y filtrar. No se incluyen nombres de pacientes.

## 2. Identidad y roles

### Superset (OIDC)

Superset no tiene usuarios locales con contraseña. Inicia sesión con OIDC contra Keycloak y mapea grupos a roles:

| Grupo de Keycloak | Roles de Superset | Alcance |
|---|---|---|
| `medicitas-superset_admin` | `Admin` | Ve todas las clínicas |
| `medicitas-superset_clinica_1` | `Gamma`, `Base`, `Clinica_1` | Solo clínica 1 |
| `medicitas-superset_clinica_2` | `Gamma`, `Base`, `Clinica_2` | Solo clínica 2 |
| `medicitas-superset_clinica_3` | `Gamma`, `Base`, `Clinica_3` | Solo clínica 3 (sin usuario ni datos semilla) |

El gestor de seguridad personalizado rechaza el login si el usuario no pertenece a ningún grupo permitido o si pertenece a **más de una** clínica. El registro automático está desactivado (`AUTH_USER_REGISTRATION = False`); las cuentas se crean en el *bootstrap*.

### Roles de base de datos del OLTP

Los roles `db_plataforma`, `db_admin_clinica`, `db_recepcion` y `db_profesional` siguen la matriz de permisos de la Etapa 1. El ETL usa una cuenta de servicio distinta, no uno de esos roles.

## 3. Row-Level Security en Superset

`infra/superset/bootstrap.py` crea, para cada uno de los cinco datasets, un conjunto de reglas con el mismo `group_key` (`medicitas_clinica`):

| Regla | Rol | Cláusula | Efecto |
|---|---|---|---|
| `medicitas_base_<dataset>` | `Base` | `1 = 0` | Deniega todo por defecto |
| `medicitas_clinica_1_<dataset>` | `Clinica_1` | `clinica_id = 1` | Solo filas de la clínica 1 |
| `medicitas_clinica_2_<dataset>` | `Clinica_2` | `clinica_id = 2` | Solo filas de la clínica 2 |
| `medicitas_clinica_3_<dataset>` | `Clinica_3` | `clinica_id = 3` | Solo filas de la clínica 3 |

Las reglas del mismo grupo se combinan con **OR**: un usuario con `Base` + `Clinica_1` obtiene `1 = 0 OR clinica_id = 1`, es decir, solo la clínica 1. Un usuario con `Gamma` pero sin rol `Clinica_N` cae en `1 = 0` y no ve filas.

La RLS de Superset es independiente de la RLS de PostgreSQL (`V3__rls.sql`): el warehouse no está en PostgreSQL y Spark Thrift no aplica esas políticas. Por eso la RLS de Superset es la barrera de fila en el plano analítico, y por eso el acceso directo a Thrift la salta (ver limitaciones).

## 4. Caché deshabilitada

La RLS depende de la identidad del usuario actual. Si Superset cacheara resultados por consulta, podría servir a la clínica 1 un resultado calculado para la 2. Por eso todas las cachés están en `NullCache`:

| Configuración | Valor |
|---|---|
| `CACHE_CONFIG` | `NullCache` |
| `DATA_CACHE_CONFIG` | `NullCache` |
| `FILTER_STATE_CACHE_CONFIG` | `NullCache` |
| `EXPLORE_FORM_DATA_CACHE_CONFIG` | `NullCache` |
| `DASHBOARD_POSITION_DATA_CACHE_CONFIG` | `NullCache` |
| `THUMBNAIL_CACHE_CONFIG` | `NullCache` |
| `cache_timeout` de los assets | `null` |

El costo es que cada vista vuelve a consultar Spark Thrift. La ganancia es que no existe una caché que pueda filtrar datos entre clínicas ni mostrar un resultado anterior a una publicación.

## 5. SQL Lab y superficie de Superset

| Restricción | Configuración | Motivo |
|---|---|---|
| Sin `CREATE TABLE AS` | `SQLLAB_CTAS = False` | Evita escribir en el warehouse desde el navegador |
| Sin `CREATE VIEW AS` | `SQLLAB_CVAS = False` | Ídem |
| Sin DML | `SQLLAB_DML = False` | Evita modificar datos |
| Sin lectura de conexiones de base de datos | `can_read` sobre `Database` revocado de `Gamma` | Una cuenta de clínica no debe ver la URI de Thrift ni explorar el catálogo |
| Sin autoregistro | `AUTH_USER_REGISTRATION = False` | Solo cuentas provisionadas |
| Límite de filas | `ROW_LIMIT = 10000` | Acota el tamaño de una respuesta |
| Acceso a datasets | Solo los cinco datasets del dashboard por rol de clínica | `configure_permissions()` |

Las cuentas de clínica usan el dashboard y sus filtros; no tienen SQL Lab ni acceso a la conexión. La cuenta `Admin` sí, y por eso no se entrega a usuarios de clínica.

## 6. Cuentas de servicio y permisos

| Cuenta | Dónde | Privilegios | Qué **no** puede |
|---|---|---|---|
| `medicitas_app` | API OLTP | `LOGIN`, `NOINHERIT`, `BYPASSRLS` para resolver la identidad antes de `SET LOCAL ROLE` | Actuar como rol de negocio sin `SET LOCAL ROLE`; leer datos de otra clínica desde la aplicación |
| `medicitas_etl` | ETL | `LOGIN`, `BYPASSRLS`; `SELECT` por columna sobre `cita`, `clinica`, `profesional`, `servicio`; `SELECT` sobre `especialidad` y `estado_cita`; `EXECUTE` sobre `fn_etl_bloquear_origen()` | Leer pacientes, notas, contacto, motivos de cancelación ni bitácora; escribir en el OLTP |
| `spark` (Thrift) | Superset → warehouse | Acceso de lectura al catálogo Hive y a `/datos/warehouse` | Nada que lo limite: `auth=NONE` y sin RLS en Spark |
| Usuario de `superset_db` | Metadatos de Superset | Dueño de su propia base | Leer el OLTP |
| Usuarios de `metastore_db` / `superset_db` | Infraestructura | Solo su base | Cruzar a otra base |

El detalle de los `GRANT` del ETL está en `database/migrations/V4__etl.sql`.

## 7. Exposición de puertos

| Puerto | Servicio | Alcance | Riesgo asumido |
|---|---|---|---|
| `80` | gateway nginx | Host | Único punto de entrada previsto |
| `5433` | PostgreSQL OLTP | Host | Comodidad de desarrollo; en producción no se publicaría |
| `6380` | Redis | Host | Ídem |
| `8082` | Airflow | Host | Interfaz de orquestación local |
| `127.0.0.1:10000` | Spark Thrift | Solo *loopback* | Cualquier proceso local puede consultar todo el warehouse sin RLS |
| — | `app`, `keycloak`, `superset` | Solo red de Compose, detrás de `gateway` | No publican puerto propio |
| `9083` | Hive Metastore | Solo red de Compose | — |

`spark-thrift-server` se enlaza explícitamente a `127.0.0.1`, no a `0.0.0.0`. Aun así, **el acceso directo a Thrift se salta la RLS de Superset** y no tiene autenticación. Es aceptable solo en el equipo local de evaluación.

## 8. Secretos y configuración

| Variable | Uso | Precaución |
|---|---|---|
| `SUPERSET_SECRET_KEY` | Firma de sesiones de Superset | Cambiar en producción; el valor de `.env.example` es público |
| `SUPERSET_OIDC_CLIENT_SECRET` | *Client* OIDC de Superset | Ídem |
| `SUPERSET_DB_PASSWORD` | Base de metadatos de Superset | Ídem |
| `ETL_DB_PASSWORD` | Contraseña de `medicitas_etl` | Ídem |
| `METASTORE_DB_PASSWORD` | Base del catálogo Hive | Ídem |
| `DB_PASSWORD` / `MEDICITAS_APP_PASSWORD` | PostgreSQL y login de la API | Ídem |
| `KEYCLOAK_ADMIN_PASSWORD` / `AIRFLOW_ADMIN_PASSWORD` | Consolas administrativas | Ídem |

`.env` está en `.gitignore` y no se versiona; solo se versiona `.env.example`. Las credenciales de ejemplo son para desarrollo y evaluación local. Keycloak corre en `start-dev` con `sslRequired: none` y el gateway habla HTTP: el cifrado en tránsito y el endurecimiento del despliegue quedan fuera del alcance de la etapa.

## 9. Pruebas

`tests/superset/test_superset_seguridad.py` (29 verificaciones) cubre login OIDC, mapeo de grupos, RLS por clínica, ausencia de cruce entre clínicas, SQL Lab bloqueado, conexión de base de datos oculta, caché deshabilitada y datos sin PII. Detalle en [`docs/testing/seguridad-superset.md`](../testing/seguridad-superset.md).

> Limitaciones: la clínica 3 tiene roles y reglas RLS pero no usuario ni datos; el acceso directo a Thrift no pasa por Superset; `auth=NONE` y el socket de Docker son aceptables solo en local.
