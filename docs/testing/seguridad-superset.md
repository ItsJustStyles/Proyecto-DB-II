# Prueba de seguridad, aislamiento y privacidad en Superset (E2-10, CA1, CA7)

Ejecutar desde la raíz del proyecto.

## Archivos

| Archivo | Para qué sirve |
| --- | --- |
| `infra/superset/superset_config.py` | Configura autenticación OIDC con Keycloak, mapeo de grupos a roles, `NullCache`, bloqueo de SQL Lab y validaciones en `MedicitasSecurityManager`. |
| `infra/superset/bootstrap.py` | Crea de forma idempotente los roles por clínica (`Clinica_1`..`Clinica_3`), permisos de acceso a datasets, reglas de Row-Level Security (`clinica_id = N` y `1 = 0` para `Base`) y revoca del rol `Gamma` la lectura de conexiones de base de datos. |
| `tests/superset/verificar_superset_seguridad.py` | Ejecuta el flujo completo de OIDC contra Keycloak y valida autorización, aislamiento RLS en todos los indicadores, ausencia de PII, bloqueo de edición/SQL Lab, no reutilización de caché y persistencia tras reinicio. |
| `tests/superset/test_superset_seguridad.py` | Una prueba de pytest por verificación (29); el módulo `verificar_superset_seguridad.py` contiene el flujo y el cliente OIDC. |

## 1. Levantar y correr la prueba

```powershell
docker compose up -d
python -m pytest tests/superset/test_superset_seguridad.py -v
```

La prueba inicia sesión por el gateway (`http://localhost`) mediante el flujo OIDC completo de Keycloak con tres usuarios (`admin1` de clínica 1, `admin2` de clínica 2 y `plataforma` con rol administrador) y ejecuta las comprobaciones directamente contra la API de Superset.

## Resultado esperado

`pytest` muestra una línea `PASSED` por verificación y resume con `29 passed` (~20 s). El verificador directo imprime lo mismo como `[PASA]`/`[FALLA]`.

| Prueba | Verifica |
| --- | --- |
| 1–3 | Inicio de sesión OIDC exitoso con Keycloak para `admin1`, `admin2` y `plataforma`. |
| 4–5 | Sincronización de grupos de Keycloak a roles de Superset: `plataforma` recibe `Admin` y los usuarios de clínica no tienen acceso administrativo. |
| 6 | Los usuarios de clínica solo visualizan los 5 datasets autorizados del dashboard. |
| 7–10 | Aislamiento RLS por clínica: `admin1` solo ve `clinica_id = 1`, `admin2` solo ve `clinica_id = 2` y `plataforma` visualiza todas las clínicas. |
| 11–12 | El filtro RLS prevalece sobre intentos de manipulación mediante cláusulas `where` o filtros en el DSL de consulta. |
| 13–14 | Acceso directo a datasets fuera del dashboard: se mantiene el filtro RLS y solo permite lectura de metadatos autorizados. |
| 15–16 | SQL Lab está bloqueado para usuarios de clínica y se rechaza la ejecución directa de SQL contra el warehouse (`403`). |
| 17–18 | `NullCache` activo: no existe reutilización de resultados en caché entre sesiones de distintas clínicas (`is_cached` nulo). |
| 19 | Las peticiones anónimas sin sesión son rechazadas (`302`/`401`/`403`). |
| 19b | El aislamiento RLS se aplica de forma uniforme en los cuatro indicadores (`citas_por_estado`, `tasa_ausentismo`, `tasa_cancelacion` y `anticipacion_promedio`). |
| 19c–19e | Las cuentas de clínica no pueden modificar datasets ni consultar o alterar reglas RLS o conexiones a bases de datos. |
| 19f | Privacidad (E2-10): ninguna columna con PII o notas clínicas de pacientes está expuesta en los datasets analíticos. |
| 20–22 | Persistencia tras reinicio (CA1): Superset reinicia sano y conserva dashboards, gráficos y acceso filtrado a los datos. |

## Si falla

| Síntoma | Causa probable |
| --- | --- |
| `superset no esta arriba` | Falta levantar el stack con `docker compose up -d` o `superset_bootstrap` aún está terminando. |
| `Superset no redirige al proveedor OIDC` | El servicio `gateway` (Nginx) o `keycloak` no está activo o `KEYCLOAK_PUBLIC_URL` no coincide con `http://localhost`. |
| Fallos en `7`–`13` o `19b` (fuga entre clínicas) | Las reglas RLS en `bootstrap.py` no se aplicaron correctamente o falta el rol `Base` (`1 = 0`) en el usuario de clínica. |
| Fallo en `17`–`18` (`is_cached` distinto de `None`) | `NullCache` fue sobrescrito en `superset_config.py`. |
| Fallo en `19f` (columnas sensibles detectadas) | Se agregó una columna de identificación o contacto de paciente en los SQL de `analytics/sql/indicadores/`. |
| Fallo en `19e` (la cuenta de clínica lista la conexión) | `superset_bootstrap` no se ejecutó después de `superset_init` y el rol `Gamma` conserva `can_read on Database` | Reconstruir y volver a correr `docker compose run --rm --no-deps superset_bootstrap`; el RLS sigue filtrando las filas por clínica |