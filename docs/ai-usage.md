# Declaración de uso de inteligencia artificial

## 19. Declaración de uso de inteligencia artificial

Las decisiones de diseño del modelo relacional, la estrategia de aislamiento multi-tenant, el manejo de transacciones concurrentes y la política de invalidación de caché fueron concebidas e implementadas por el grupo. Se utilizaron **Gemini** y **Claude** únicamente como herramientas de apoyo puntual para acelerar tareas repetitivas, depurar errores específicos de sintaxis o configuración y estructurar casos de prueba, verificando de forma manual cada salida antes de integrarla al repositorio.

| Herramienta | Para qué se usó | Partes del proyecto | Qué se verificó manualmente |
|---|---|---|---|
| Gemini / Claude | Generación de bloques de datos de prueba repetitivos (pacientes, horarios semanales y citas históricas) y revisión de sintaxis en bloques anónimos `DO $$` y triggers de PostgreSQL. | Scripts SQL de datos semilla (`V2__seed.sql`) y restricciones de exclusión (`gist` con `tstzrange`). | Ejecución limpia desde cero mediante Flyway (`docker compose down -v`), comprobación de integridad referencial, zonas horarias (`America/Costa_Rica`) y rechazo de solapes en `psql`. |
| Gemini | Depuración de errores de validación de checksum en Flyway, comunicación interna entre contenedores (`keycloak` vs. `localhost`) y mapeo de códigos `SQLSTATE` de `psycopg` a respuestas HTTP. | `docker-compose.yml`, `.env.example`, `backend/app/db.py` y `backend/app/config.py`. | Arranque completo con `docker compose up` tras copiar `.env.example`, validación de códigos HTTP (`201`, `401`, `403`, `409`, `422`) en Swagger UI y revisión de permisos de roles de base de datos. |
| Claude / Gemini | Estructuración inicial de esquemas de validación de entrada/salida y apoyo para integrar el patrón transaccional `Tx` en los endpoints de agenda y disponibilidad. | `backend/app/schemas.py` y `backend/app/routers/agenda.py`. | Pruebas manuales de reserva, cancelación, bloqueos y permisos por rol en `/docs`, comprobando que las llaves versionadas en Redis (`ver:dia` y `ver:prof`) se invaliden tras cada commit. |
| Claude | Apoyo en el diseño de escenarios borde para las pruebas automatizadas de carrera concurrente (dos clientes compitiendo por el mismo espacio) e intentos de fuga entre clínicas. | Suite de pruebas automatizadas (`tests/backend/`). | Ejecución reproducible de la suite contra la pila real de Docker Compose (PostgreSQL, Redis y Keycloak activos), verificando que cada invariante (`I1`–`I8`) se cumpla sin falsos positivos. |
| Gemini | Revisión de claridad, redacción técnica y formato de tablas en la documentación del repositorio. | `README.md` e informe técnico en Markdown. | Contrastación directa de cada explicación, diagrama, plan de ejecución (`EXPLAIN ANALYZE`) y medición de tiempos de caché contra el código y las salidas reales del sistema. |

### Etapa 2

Las filas de esta tabla quedan como `[CONFIRMAR]`: el grupo debe completar qué herramienta se usó en cada parte y qué verificó antes de entregar. No se declara un uso que no se pueda sustentar.

| Herramienta | Para qué se usó | Partes del proyecto | Qué se verificó manualmente |
|---|---|---|---|
| `[CONFIRMAR]` | Apoyo en la escritura de las transformaciones PySpark (deduplicación, claves sustitutas, banderas) | `analytics/etl/transform.py` | `[CONFIRMAR: revisión y prueba ejecutada]` |
| `[CONFIRMAR]` | Apoyo en la configuración de Airflow, el DAG y los parámetros de reproceso | `analytics/dags/medicitas_etl_dag.py`, `docker-compose.yml` | `[CONFIRMAR: ejecución del DAG y reproceso]` |
| `[CONFIRMAR]` | Apoyo en la configuración de Superset, roles, RLS y assets del dashboard | `infra/superset/bootstrap.py`, `infra/superset/assets/`, `superset_config.py` | `[CONFIRMAR: prueba de aislamiento y revisión de assets]` |
| `[CONFIRMAR]` | Apoyo en la redacción de la documentación de la Etapa 2 y del informe de rendimiento | `docs/analytics/`, `docs/testing/rendimiento.md`, `README.md` | `[CONFIRMAR: contraste con código y evidencias]` |
| `[CONFIRMAR]` | Apoyo en la estructuración de pruebas de extracción, pipeline, indicadores y Superset | `tests/analytics/`, `tests/superset/` | `[CONFIRMAR: corrida completa de la suite]` |

La declaración de la Etapa 1 se mantiene arriba; esta sección solo añade el trabajo nuevo y no atribuye al grupo decisiones que no pueda explicar en la defensa.
