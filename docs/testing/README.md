# Pruebas

## 15. Pruebas

La suite vive en `tests/backend/` (`unit/` para las unitarias y `unit/integration/` para las de integración) y usa **pytest**. Tiene dos niveles: pruebas **unitarias**, que aíslan la lógica de dominio y no necesitan la pila, y pruebas de **integración**, que ejercitan la API real, Keycloak real, Redis real y PostgreSQL real levantados por Compose (marcadas con `@pytest.mark.integration`). Cada invariante (I1 a I8) tiene al menos una prueba; la trazabilidad completa está en la [§13](../traceability.md#13-requisitos-funcionales-e-invariantes-trazabilidad).

### 15.1 Cómo ejecutar las pruebas

Con la pila arriba y el servicio de pruebas `app_test` (perfil `test` de Compose) levantado, desde la raíz del repositorio:

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build app_test
```

Es un único comando, sin preparación manual de datos: las pruebas parten de los datos semilla de `V2__seed.sql` y obtienen sus propios tokens de Keycloak. La opción `-v` lista cada prueba y `-s` deja ver la salida de la medición de latencia de la caché.

Variantes útiles:

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test pytest -m "not integration"   # solo unitarias
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test pytest -m integration         # solo integración
docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test pytest -s -k latencia         # solo la medición de caché
```

| Dato | Valor |
|---|---|
| Comando único | `docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test pytest -v -s` |
| Frameworks y bibliotecas | Python 3.12, `pytest` 9.2, `httpx` (cliente HTTP), `psycopg` (pruebas del motor), `PyJWT` (token con firma ajena) |
| Ubicación | `tests/backend/unit/` (unitarias) y `tests/backend/unit/integration/` (integración); configuración en `pytest.ini` |
| Datos de partida | Datos semilla de `V2__seed.sql` (sin preparación manual) |
| Duración | 31.51 s para las 96 pruebas |

**Variables de entorno de las pruebas** (tienen valor por defecto):

| Variable | Valor por defecto | Uso |
|---|---|---|
| `TEST_BASE_URL` | `http://localhost:8000` | URL de la API bajo prueba |
| `TEST_KEYCLOAK_TOKEN_URL` | `http://localhost:8080/realms/medicitas/protocol/openid-connect/token` | Endpoint donde se piden los tokens |
| `DATABASE_URL` | — (la define Compose) | Conexión de `test_motor.py`, que se conecta como la aplicación y hace `SET ROLE` |

**Diseño de la suite para que sea repetible:**

- Las pruebas que reservan buscan un espacio libre en una fecha futura **aleatoria** (entre 3 y 28 días), de modo que corridas sucesivas no chocan entre sí.
- Toda cita creada se cancela al terminar (fixture `limpiar_citas`) y todo horario, bloqueo o cambio de servicio se revierte en un `finally`, dejando el estado como estaba.
- Los tokens se piden una sola vez por usuario y se reutilizan durante la sesión.

### 15.1.1 Pruebas de analítica y Superset

Corren desde el host con la pila levantada, fuera de `app_test`. Necesitan `pytest`, `requests`, `pyhive` y el resto de dependencias de `requirements-dev.txt`:

```powershell
pip install -r requirements-dev.txt
docker compose up -d
python -m pytest tests/analytics tests/superset -v --durations=10
```

Las pruebas de analítica comparten un único reinicio de servicios, fijado por `tests/analytics/conftest.py`; no deben correr en paralelo con otras tareas sobre la pila. Las marcas `destructivo` y `lento` permiten excluir las pruebas que reinician contenedores o tardan minutos (`-m "not destructivo"`, `-m "not lento"`).

| Archivo | Pruebas | Duración aproximada | Qué cubre |
|---|---:|---:|---|
| `tests/analytics/test_ca1_instalacion.py` | 5 | 53 s | Salud, DAG cargado, tablas consultables y persistencia tras reiniciar Metastore y Thrift |
| `tests/analytics/test_metastore.py` | 9 | 76 s | Esquema Hive en PostgreSQL, volumen compartido y persistencia del catálogo |
| `tests/analytics/test_thrift_server.py` | 8 | 56 s | Sesión Beeline, tablas y hechos consultables, persistencia tras reiniciar |
| `tests/analytics/test_extract.py` | 8 | 71 s | Extracción inicial, incremental, fallo simulado y reintento |
| `tests/analytics/test_indicadores.py` | 1 | 44 s | Conjunto de control de 15 citas y conciliación con Superset |
| `tests/analytics/test_pipeline.py` | 1 | 152 s | Pipeline completo API → OLTP → warehouse, cuarentena y recuperación |
| `tests/superset/test_superset_seguridad.py` | 29 | 20 s | OIDC, roles, RLS, SQL Lab, caché y privacidad |

El total de la suite de analítica y Superset es **61 pruebas** (32 + 29) y ronda los **8–9 minutos** en el equipo de desarrollo. Detalle por archivo en [etl.md](etl.md), [hive-metastore.md](hive-metastore.md), [indicadores.md](indicadores.md), [instalacion-limpia.md](instalacion-limpia.md), [rendimiento.md](rendimiento.md), [spark-thrift-server.md](spark-thrift-server.md) y [seguridad-superset.md](seguridad-superset.md). Comandos sueltos, por archivo y de backend (unitarias, integración o ambas): [totalTests.md](totalTests.md).

### 15.2 Estrategia

| Tipo | Archivos | Qué ejercita |
|---|---|---|
| **Unitarias** | `test_permisos.py` · `test_slots.py` · `test_tenancy.py` | Matriz de permisos (24 combinaciones permiso × rol, más el aislamiento del administrador de plataforma y la denegación por defecto); algoritmo `calcular_slots` (bloques, jornada partida, citas, bloqueos, espacios pasados, duración); guarda de `tenancy.py` (consulta sin `%(clinica_id)s` rechazada, clínica del llamador sobrescrita, identidad sin clínica) |
| **Integración: ciclo de la cita** | `test_ciclo_cita.py` · `test_servicios_duracion.py` · `test_horarios_bloqueos.py` | Reservar, reprogramar, cancelar y desenlace con sus códigos; transiciones inválidas; I2, I3 e I4 |
| **Integración: concurrencia (I1)** | `test_carrera.py` | Carrera por el último espacio, contención de 8 clientes y reprogramaciones simultáneas |
| **Integración: aislamiento (I5)** | `test_aislamiento.py` | Intentos deliberados de fuga entre clínicas |
| **Integración: identidad (RF17)** | `test_identidad.py` | 401, 403 y 200; token con firma ajena; cuerpo mal formado |
| **Integración: caché (I7, I8)** | `test_cache.py` · `test_cache_disponibilidad.py` | Consultar → reservar → reconsultar; reprogramación entre fechas; cambio de horario; medición de latencia |
| **Integración: auditoría y motor (I6)** | `test_auditoria.py` · `test_motor.py` | Bitácora append-only, roles de mínimo privilegio, claves foráneas compuestas y triggers directamente contra PostgreSQL |

### 15.3 Resultados de la ejecución

> La salida de esta sección se capturó **antes de la reorganización** del repositorio. Las rutas `tests/unit/...` de las líneas de pytest hoy corresponden a `tests/backend/unit/...` y `tests/backend/integration/...`; los resultados y los códigos HTTP no cambiaron. La ejecución vigente se hace con el comando de §15.1.

| Suite | Total | Aprobadas | Fallidas | Duración |
|---|---:|---:|---:|---|
| Unitarias | 39 | 39 | 0 | — |
| Integración | 57 | 57 | 0 | — |
| **Total** | **96** | **96** | **0** | **31.51 s** |

Los totales cuentan las parametrizaciones (24 casos en `test_matriz` y 9 en las pruebas de bitácora de `test_motor.py`). El único aviso de la ejecución (`InsecureKeyLengthWarning`) proviene de `test_token_con_firma_ajena_es_401`, que firma a propósito con una llave de 7 bytes para forjar un token; es esperado y no afecta el resultado.

Salida de la ejecución (resumida: cada una de las 96 pruebas aparece como `PASSED` en la salida completa):

```text
$ docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test pytest -v -s
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0
rootdir: /srv
configfile: pytest.ini
testpaths: tests
collected 96 items

tests/unit/integration/test_aislamiento.py::test_listado_con_clinica_id_manipulado_devuelve_solo_la_propia PASSED
tests/unit/integration/test_aislamiento.py::test_acceso_directo_por_id_ajeno_es_404 PASSED
[...]
tests/unit/integration/test_cache_disponibilidad.py::test_medicion_latencia_antes_y_despues_de_cache
[Benchmark RF7] MISS (PostgreSQL): 10.58 ms | HIT (Redis) promedio: 3.84 ms | mediana: 3.57 ms
PASSED
tests/unit/integration/test_carrera.py::test_dos_recepcionistas_un_solo_espacio PASSED
tests/unit/integration/test_carrera.py::test_muchos_clientes_un_solo_espacio PASSED
tests/unit/integration/test_carrera.py::test_reprogramaciones_concurrentes_de_la_misma_cita PASSED
[...]
tests/unit/test_tenancy.py::test_identidad_sin_clinica_no_consulta_tablas_de_negocio PASSED

=========================== warnings summary ===========================
tests/unit/integration/test_identidad.py::test_token_con_firma_ajena_es_401
  InsecureKeyLengthWarning: The HMAC key is 7 bytes long, which is below the minimum recommended length of 32 bytes for SHA256.

======================= 96 passed, 1 warning in 31.51s =======================
```

### 15.4 Pruebas obligatorias del núcleo

#### a) Prueba de carrera (I1)

Archivo: `test_carrera.py`.

| Aspecto | Detalle |
|---|---|
| Escenario | Dos recepcionistas (`recep1a` y `recep1b`) reservan el **mismo** espacio libre de un profesional, con pacientes distintos para aislar I1 de I2 |
| Resultado esperado | Exactamente un `201` y un `409 ESPACIO_TOMADO`; una sola cita vigente en ese instante |
| Reproducibilidad | Cada cliente corre en su propio hilo, con su propia conexión HTTP y su propio token. Un `threading.Barrier` libera a todos los hilos al mismo tiempo, y la prueba se repite en rondas con espacios distintos |
| Repeticiones | 10 rondas con dos clientes; una prueba con 8 clientes simultáneos por un mismo espacio (exactamente un `201` y siete `409`); una prueba de dos reprogramaciones simultáneas de la misma cita |
| Verificación de "sin duplicados" | Tras cada ronda se consulta la agenda y se cuenta que haya exactamente **una** cita vigente en ese instante para ese profesional |
| Resultado obtenido | Ver la salida de [§14.3](README.md#153-resultados-de-la-ejecución) |

La carrera sobre **reprogramación** (RF10) verifica que una gana y la otra recibe `409`: la cita original se bloquea con `SELECT … FOR UPDATE`, de modo que la perdedora la encuentra ya `REPROGRAMADA`, y al final queda una sola cita vigente. Que la original siga vigente cuando la reprogramación falla se comprueba en `test_ciclo_cita.py::test_reprogramar_a_espacio_ocupado_deja_la_original_intacta`.

#### b) Pruebas de aislamiento (I5)

Cada fila es un intento deliberado de romper el aislamiento con una sesión autenticada en la Clínica Norte contra datos de la Clínica Sur.

| # | Intento de fuga | Resultado esperado | Prueba |
|---|---|---|---|
| 1 | Acceso directo por id ajeno: `GET /pacientes/{id}`, `GET /pacientes/{id}/citas`, `PATCH /pacientes/{id}`, `GET /citas/{id}`, cancelar y registrar desenlace de una cita ajena | `404 NO_ENCONTRADO` en todos | `test_aislamiento::test_acceso_directo_por_id_ajeno_es_404` |
| 2 | `GET /pacientes` con `clinica_id`, `clinicaId` o `tenant` apuntando a otra clínica | El parámetro se ignora; el resultado es idéntico al propio y no contiene pacientes ajenos | `test_aislamiento::test_listado_con_clinica_id_manipulado_devuelve_solo_la_propia` |
| 3 | `POST /pacientes` con `"clinica_id": 2` en el cuerpo | Se crea en la clínica propia; no aparece en la clínica 2 | `test_aislamiento::test_clinica_id_en_el_cuerpo_no_tiene_efecto` |
| 4 | `POST /citas` con paciente, profesional o servicio de otra clínica | Paciente y servicio: `422` (el paciente con `REFERENCIA_INVALIDA`, por la FK compuesta); profesional: `404` o `422` | `test_aislamiento::test_no_se_puede_reservar_con_paciente_o_servicio_de_otra_clinica` |
| 5 | `GET /profesionales/{id}/disponibilidad` con un profesional ajeno | `404` o `422` | `test_aislamiento::test_disponibilidad_de_profesional_ajeno_es_404` |
| 6 | `GET /bitacora` sin filtro y filtrando por un paciente ajeno | Ninguna fila de pacientes ajenos; lista vacía con el filtro | `test_aislamiento::test_bitacora_solo_muestra_la_propia_clinica` |
| 7 | Leer la nota clínica de una cita ajena | `404` | `test_aislamiento::test_notas_de_otra_clinica_no_son_accesibles` |
| 8 | Consulta de negocio sin el marcador `%(clinica_id)s` | `TenantGuardError` | `test_tenancy::test_consulta_sin_filtro_es_rechazada` |
| 9 | El llamador (o un parámetro manipulado) pasa otra `clinica_id` a la capa de datos | Gana la clínica de la identidad | `test_tenancy::test_clinica_del_llamador_se_sobrescribe_con_la_de_la_identidad` |
| 10 | Identidad sin clínica intenta consultar tablas de negocio | `TenantGuardError` | `test_tenancy::test_identidad_sin_clinica_no_consulta_tablas_de_negocio` |
| 11 | En el motor: insertar una cita de la clínica 1 con un paciente de la clínica 2 | `ForeignKeyViolation` (FK compuesta) | `test_motor::test_fk_compuesta_impide_cita_con_paciente_de_otra_clinica` |
| 12 | En el motor: `UPDATE … SET clinica_id` sobre `paciente` o `cita` | `InsufficientPrivilege` | `test_motor::test_ningun_rol_puede_cambiar_la_clinica_de_una_fila` |

#### c) Pruebas de identidad (RF17)

| Caso | Resultado esperado | Prueba |
|---|---|---|
| Ruta protegida sin token | `401` | `test_identidad::test_ruta_protegida_sin_token_es_401` |
| Token malformado | `401` | `test_identidad::test_token_basura_es_401` |
| JWT con forma válida pero firmado con otra llave (HS256) | `401` | `test_identidad::test_token_con_firma_ajena_es_401` |
| Token válido de un rol sin permiso (recepción o administrador de clínica creando clínicas, profesional reservando, recepción consultando la bitácora, profesional listando usuarios, plataforma leyendo pacientes) | `403` | `test_identidad::test_rol_incorrecto_es_403` |
| Token válido del rol adecuado | `200` | `test_identidad::test_rol_correcto_funciona` |
| Cuerpo JSON mal formado, recurso inexistente, `/health` | `422`, `404`, `200`; el servicio sigue operativo | `test_identidad::test_cuerpo_mal_formado_no_tumba_el_servicio` |
| Profesional intenta registrar el desenlace de una cita que no es suya | `403` | `test_ciclo_cita::test_profesional_registra_desenlace_solo_de_sus_citas` |
| Matriz de permisos completa (permiso × rol) | Según [§12](../api.md#12-matriz-de-permisos) | `test_permisos::test_matriz` (24 casos) y `test_el_administrador_de_plataforma_no_accede_a_datos_clinicos` |
| Permiso desconocido | Denegado | `test_permisos::test_permiso_desconocido_se_deniega` |

#### d) Prueba de la caché (I8)

| Paso | Acción | Resultado esperado | Prueba |
|---|---|---|---|
| 1 | Consultar la disponibilidad dos veces (la segunda se sirve desde la caché) | Ambas respuestas coinciden y el espacio *E* aparece | `test_cache::test_reserva_invalida_la_cache_de_inmediato` |
| 2 | Reservar el espacio *E* | `201` | ídem |
| 3 | Volver a consultar **sin esperar** al TTL | *E* ya no aparece, y desaparece también el espacio contiguo que se solapa | ídem |
| 4 | Cancelar la cita | `200` | `test_cache::test_cancelar_libera_el_espacio_de_inmediato` |
| 5 | Volver a consultar | *E* reaparece (I7) | ídem |

Casos adicionales que sostienen I8:

| Caso | Resultado esperado | Prueba |
|---|---|---|
| Reprogramar una cita de una fecha a otra | Se invalidan las dos fechas: el espacio de origen reaparece y el de destino desaparece | `test_cache_disponibilidad::test_reprogramar_entre_dias_actualiza_cache_origen_y_destino` |
| Agregar un bloque semanal a un día cuya lista vacía ya estaba en caché | La siguiente consulta devuelve los espacios nuevos | `test_cache_disponibilidad::test_cambio_horario_semanal_invalida_cache_del_profesional` |
| Registrar y eliminar un bloqueo con la caché llena | La disponibilidad se retira y luego vuelve | `test_cache::test_bloqueo_retira_disponibilidad_aunque_haya_cache` |

#### e) Prueba de la bitácora (I6)

| Caso | Resultado esperado | Prueba |
|---|---|---|
| `UPDATE`, `DELETE` y `TRUNCATE` sobre `bitacora_auditoria` con cada uno de los tres roles de BD (9 combinaciones) | `InsufficientPrivilege` | `test_motor::test_bitacora_no_admite_update_delete_ni_truncate` |
| Recepción y profesional leyendo la bitácora | `InsufficientPrivilege` | `test_motor::test_recepcion_y_profesional_no_leen_bitacora` |
| Leer el detalle de un paciente | Aparece un registro nuevo `LECTURA` / `PACIENTE_CONTACTO` | `test_auditoria::test_lectura_y_actualizacion_de_paciente_registran_auditoria` |
| Cambiar el teléfono de un paciente | Aparece un registro nuevo `ACTUALIZACION` / `PACIENTE_CONTACTO` | ídem |
| Leer una nota clínica | Aparece un registro nuevo `LECTURA` / `NOTA_CLINICA` | `test_auditoria::test_lectura_de_nota_clinica_registra_auditoria` |
| Filtros por `usuario_id` y `paciente_id` (RF19) | Solo coincidencias exactas | `test_auditoria::test_filtros_bitacora_y_rutas_inmutables_en_api` |
| `DELETE`, `PATCH` y `PUT` sobre `/bitacora/{id}` | `404` o `405` (la API no expone rutas de modificación) | ídem |

Otras garantías del motor verificadas directamente contra PostgreSQL (`test_motor.py`): administrador de clínica, recepción y plataforma no leen `nota_clinica`; el rol de plataforma no accede a `paciente`, `cita`, `profesional` ni `bitacora_auditoria`; una cita en estado final no admite transición (SQLSTATE `MC001`); una nota solo se admite sobre una cita atendida.

### 15.5 Medición de la caché

La prueba `test_cache_disponibilidad::test_medicion_latencia_antes_y_despues_de_cache` mide la misma consulta en dos condiciones y las imprime para el informe (se ve con `-s`).

| Escenario | Sin caché (*miss*) | Con caché (*hit*) | Mejora |
|---|---|---|---|
| Latencia de `GET /profesionales/{id}/disponibilidad` (ms) | 10.58 | 3.84 (promedio de 30) | −64 % (≈ 2.8× más rápido) |
| Mediana de los 30 *hits* (ms) | — | 3.57 | −66 % (≈ 3.0× más rápido, frente al *miss*) |

Metodología: se elige un día hábil a 60 días, que ninguna prueba consulta, para forzar un *miss* real (consulta a PostgreSQL, cálculo de espacios y escritura en Redis). Luego se hacen 30 consultas idénticas servidas desde Redis y se verifica que todas devuelven los mismos espacios que el *miss*. La latencia se mide por HTTP desde el cliente de pruebas, por lo que incluye la validación del token y la resolución de la identidad, además del acceso al dato. Se reporta el promedio y la mediana de los *hits* frente a un único *miss*. La medición se hizo en una máquina de desarrollo con Docker en Windows y con los datos semilla, que son pocos; los valores absolutos varían entre corridas y la diferencia debería crecer con más datos, porque el *miss* cuesta más cuanto más citas haya que leer y el *hit* no.
### 15.6 Índices y planes de ejecución

Cada índice se justifica con el plan de la consulta que pretende servir, empezando por RF7. Los planes se obtuvieron con `EXPLAIN (ANALYZE, BUFFERS)` sobre un volumen de prueba cargado **dentro de una transacción que termina en `ROLLBACK`**, de modo que la base queda intacta. El script que generó esos planes no se conservó en el repositorio; el volumen y los planes medidos se documentan a continuación.
**Volumen de prueba** (todo en la Clínica 1, seguido de `ANALYZE`):

| Tabla | Filas añadidas | Características |
|---|---:|---|
| `cita` | 10 000 | Estado `ATENDIDA` (2), una cada hora desde 2025-01-01, todas del mismo paciente y del mismo profesional |
| `bloqueo_agenda` | 3 000 | Un bloqueo de una hora por día, del mismo profesional |
| `bitacora_auditoria` | 15 000 | Registros `LECTURA` sobre el mismo paciente |

Las citas se cargaron como atendidas porque una cita vigente tendría que cumplir el horario del profesional (I3) y no solaparse con otra (I1 e I2).

**Consulta de RF7 (citas vigentes de un profesional en un día):**

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT inicio, fin
  FROM cita
 WHERE clinica_id = 1
   AND profesional_id = (SELECT profesional_id FROM profesional WHERE clinica_id = 1 LIMIT 1)
   AND estado_id = 1
   AND inicio < '2026-12-02' AND fin > '2026-12-01';
```

**Resultados:**

| Consulta | Índice esperado | Índice que usó el plan | Plan (resumen) | Ejecución |
|---|---|---|---|---|
| RF7 — citas del profesional en un día | `ix_cita_prof_inicio` | `ex_cita_profesional_sin_solape` (GiST, parcial `estado_id = 1`) | *Index Scan*, 4 buffers | 0.490 ms |
| RF7 — bloqueos del día (predicado distinto del de la API) | `ix_bloqueo_prof_rango` | Ninguno | *Seq Scan* sobre 3 000 filas, 77 buffers | 0.896 ms |
| RF16 — historial del paciente | `ix_cita_paciente_inicio` | Ninguno | *Seq Scan* + *Sort* (10 001 filas devueltas), 310 buffers | 4.920 ms |
| RF21 — conteo por estado de la clínica | `ix_cita_clinica_inicio` | `ix_cita_clinica_inicio` | *Index Scan* + *GroupAggregate*, 2 buffers | 1.182 ms |
| RF19 — bitácora por paciente | `ix_bitacora_paciente` | `bitacora_auditoria_pkey` (recorrido inverso) | *Index Scan Backward* con *Limit* 50, 6 buffers | 0.088 ms |

**Lectura de los planes:**

- **RF7, citas.** La consulta tarda 0.49 ms y lee 4 buffers aunque `cita` tiene más de 10 000 filas. Los índices de RF7 son parciales (`estado_id = 1`), así que el historial atendido no entra en ellos y el costo de consultar la disponibilidad no crece con el historial. El planificador eligió el índice GiST de la *exclusion constraint* (I1), que también es parcial y cubre `profesional_id`, en lugar de `ix_cita_prof_inicio`. Como el volumen cargado son citas atendidas, el plan demuestra esa independencia del historial, pero no el comportamiento con muchas citas vigentes de un mismo profesional.
- **RF7, bloqueos.** Este plan se midió con el predicado `inicio < X AND fin > Y`, que no es el que usa la API: `agenda.py` consulta con `tstzrange(inicio, fin) && tstzrange(...)`, la forma que admite el índice GiST de expresión `ix_bloqueo_prof_rango`. Por eso el recorrido secuencial de esta fila no refleja la consulta real.
- **RF16.** El recorrido secuencial es correcto para estos datos: la consulta devuelve 10 001 de las 10 007 filas de `cita`, porque todas las citas de prueba pertenecen al mismo paciente, y con esa selectividad un índice no ayuda. El plan no es representativo de un paciente con pocas citas.
- **RF21.** Usó el índice esperado. El rango de diciembre de 2026 no contiene citas del volumen de prueba (son de 2025), por lo que el plan devuelve 0 filas y el tiempo de 1.182 ms está dominado por la planificación (2.284 ms).
- **RF19.** Con `ORDER BY bitacora_id DESC LIMIT 50` y todas las filas del mismo paciente, recorrer la clave primaria hacia atrás encuentra las 50 filas en 6 buffers sin necesitar `ix_bitacora_paciente`. El plan no demuestra ese índice.

**Conclusión.** Los planes confirman que RF7 no depende del volumen histórico y que RF21 usa su índice. En RF7 (bloqueos), RF16 y RF19 el plan no usó el índice esperado, por la forma de los datos de prueba o porque el predicado medido no era el de la API; esos tres índices quedan por justificar con una carga más representativa (varios pacientes y, para los bloqueos, la consulta real de `agenda.py`).

### 15.7 Cobertura

| Métrica | Valor |
|---|---|
| Requisitos funcionales con prueba directa | 15 / 21 (RF5 a RF14, RF16 a RF20 ya cuentan; ver brechas) |
| Requisitos con prueba parcial | 4 (RF2, RF3, RF4, RF15) |
| Requisitos sin prueba | 2 (RF1, RF21) |
| Invariantes con al menos una prueba | 8 / 8 |


La cobertura de líneas solo se mide con `pytest-cov` sobre el código que corre dentro del proceso de pytest. Las pruebas de integración atacan la API por HTTP, de modo que el código del servidor no se contabiliza en ellas; la cifra refleja sobre todo las pruebas unitarias.

**Brechas conocidas** (casos que la suite aún no ejercita):

| Caso | Situación |
|---|---|
| RF1: alta de clínica con su primer administrador | Solo se prueba el `403` de los roles que no pueden hacerla |
| RF2: alta, cambio de rol y baja lógica de usuarios | Solo se prueba el listado (`200` / `403`) |
| RF3 y RF4: alta de servicios y de profesionales, habilitar o retirar servicios | Solo se prueba la modificación de la duración de un servicio |
| RF15: `POST` y `PUT` de la nota por la API | Se prueba la lectura auditada y la regla del motor, no la escritura vía API |
| RF21: conteo de citas por estado | Sin prueba |
| Token expirado → `401` | Sin prueba automatizada |
| Usuario válido en Keycloak pero sin registro en `usuario` → `403 USUARIO_NO_REGISTRADO` | Sin prueba automatizada |
| Triggers de la bitácora (`trg_bitacora_no_update_delete`, `trg_bitacora_no_truncate`) | La prueba del motor choca antes con la barrera de privilegios; el trigger no se ejercita por separado |

### 15.8 Etapa 2

La Etapa 2 añade pruebas de analítica y Superset que no viven en `app_test`. La tabla siguiente resume qué se ejecuta y deja el resultado de la última corrida como `[COMPLETAR]` para no declarar una salida que no esté adjunta.

| Suite / prueba | Pruebas | Comando | Resultado obtenido |
|---|---:|---|---|
| Analítica completa | 32 | `python -m pytest tests/analytics -v` | `[COMPLETAR: salida de la corrida]` |
| Superset (seguridad, RLS y privacidad) | 29 | `python -m pytest tests/superset -v` | `[COMPLETAR: salida de la corrida]` |
| Regresión del backend | 96 | `docker compose -f docker-compose.yml -f docker-compose.test.yml exec app_test python -m pytest -v` | `[COMPLETAR: salida de la corrida]` |
| Medición E2-12 | 5 repeticiones × 2 variantes | `python scripts/medir_rendimiento.py` | `[COMPLETAR: salida de la corrida]` |

Los criterios `CA1`–`CA8` y los requisitos `E2-1`–`E2-12` se mapean a estas pruebas en [`docs/traceability.md`](../traceability.md). El detalle del benchmark, sus condiciones y sus límites está en [rendimiento.md](rendimiento.md).
