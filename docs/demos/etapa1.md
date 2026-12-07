# Video de demostración — Etapa 1

**MediCitas · Arquitectura e Ingeniería de Datos · Proyecto Semestral, Etapa 1**

## Enlace

▶️ **[Ver el video de la demostración](https://youtu.be/V-FibUTlYPM)**

`https://youtu.be/V-FibUTlYPM`

## Datos del video

| Campo | Valor |
|---|---|
| Plataforma | YouTube |
| Duración | `07:19` |
| Edición | Sin edición |
| Versión del sistema mostrada | Tag o commit de la Etapa 1: `etapa1` / `COMMIT` |
| Integrantes que participan | `Justin Lacayo`, `Gabriel Solano` |

## Contenido

| Minuto | Qué se muestra |
|---|---|
| `00:08` | Clonación del repositorio `Proyecto-DB-II`, apertura en Visual Studio Code, copia de `.env.example` a `.env` y arranque de los servicios con `docker compose up -d --build` (`db`, `redis`, `flyway`, `keycloak`, `app`) |
| `01:02` | Recorrido por `docker-compose.yml` y estructura del proyecto: base de datos PostgreSQL (`MediCitas`), caché en Redis, migraciones y seed con Flyway, autenticación con Keycloak y empaquetado del backend (`app`) |
| `01:48` | Base de datos y servicios de prueba (`db_test`, `flyway_test`, `app_test`) y documentación de la suite en `README.md` |
| `02:29` | Levantamiento del entorno de pruebas (`docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build app_test`) y ejecución de pruebas automatizadas con `pytest`: 39 unitarias, 57 de integración y medición de latencia de caché (miss en PostgreSQL vs. hit en Redis) |
| `03:54` | Pruebas del flujo en `medicitas.http`: obtención de tokens vía Keycloak para recepción, profesional y admin de Clínica 1, y admin de Clínica 2 |
| `04:48` | Consulta de disponibilidad (comparación entre consulta a PostgreSQL y respuesta cacheada en Redis), creación de una cita (`ID 8`) y rechazo (`409 Conflict` / `ESPACIO_TOMADO`) al intentar reservar el mismo espacio |
| `05:34` | Validación de aislamiento multiclínica (`404 Not Found` al leer una cita de Clínica 2 con token de Clínica 1) y control de permisos en bitácora (`403 Forbidden` con rol de recepción vs. `200 OK` con rol de admin) |
| `06:15` | Exploración de la API en Swagger UI (`localhost:8000/docs#/`), autorización con Bearer token y consulta `GET /api/v1/citas/{cita_id}` para el `ID 8` (`200 OK`) |