# Trazabilidad y criterios de aceptación

## 13. Requisitos funcionales e invariantes: trazabilidad


### 13.1 Requisitos funcionales
 
| RF | Descripción | Implementación | Prueba(s) | Estado |
|---|---|---|---|---|
| RF1 | Alta de clínica con su primer administrador | `POST /clinicas` · función `crear_clinica` | Solo el `403` de roles no autorizados: `test_identidad::test_rol_incorrecto_es_403` | ⚠️ parcial |
| RF2 | Gestión de usuarios (alta, baja lógica, rol) | `POST/GET/PATCH /usuarios` | Solo el listado: `test_identidad::test_rol_correcto_funciona` | ⚠️ parcial |
| RF3 | Catálogo de servicios | `POST/GET/PATCH /servicios` | `test_servicios_duracion::test_cambiar_duracion_servicio_no_altera_citas_ya_agendadas` (modificación) | ⚠️ parcial |
| RF4 | Profesionales y servicios habilitados | `/profesionales` y `/profesionales/{id}/servicios` | Listado usado por `conftest::datos_clinica` | ⚠️ parcial |
| RF5 | Horario semanal (varios bloques por día) | `/profesionales/{id}/horarios` · `/horarios/{id}` | `test_horarios_bloqueos::test_eliminar_horario_impide_reservar_en_esa_franja` · `test_cache_disponibilidad::test_cambio_horario_semanal_invalida_cache_del_profesional` | ✅ |
| RF6 | Bloqueos de agenda y conflictos | `/profesionales/{id}/bloqueos` · `/bloqueos/{id}/conflictos` | `test_horarios_bloqueos::test_bloqueo_lista_citas_en_conflicto_sin_cancelarlas` · `test_reserva_dentro_de_bloqueo_es_rechazada` | ✅ |
| RF7 | Espacios disponibles de un profesional en una fecha | `GET /profesionales/{id}/disponibilidad` | `test_slots` (8 unitarias) · `test_cache::test_reserva_invalida_la_cache_de_inmediato` · `test_cache_disponibilidad::test_medicion_latencia_antes_y_despues_de_cache` | ✅ |
| RF8 | Disponibilidad por servicio en un rango | `GET /disponibilidad` | `test_cache::test_disponibilidad_por_servicio_en_rango` | ✅ |
| RF9 | Reservar una cita | `POST /citas` | `test_ciclo_cita::test_reservar_concedida_y_duracion_la_fija_el_servicio` · `test_reserva_invalida_es_422` · `test_espacio_ya_tomado_es_409` · `test_carrera` | ✅ |
| RF10 | Reprogramar atómicamente | `POST /citas/{id}/reprogramar` | `test_ciclo_cita::test_reprogramar_cancelar_y_estados_finales` · `test_reprogramar_a_espacio_ocupado_deja_la_original_intacta` · `test_carrera::test_reprogramaciones_concurrentes_de_la_misma_cita` | ✅ |
| RF11 | Cancelar con motivo y usuario | `POST /citas/{id}/cancelar` | `test_ciclo_cita::test_reprogramar_cancelar_y_estados_finales` | ✅ |
| RF12 | Registrar desenlace (solo pasada la hora) | `POST /citas/{id}/desenlace` | `test_ciclo_cita::test_desenlace_solo_tras_la_hora_de_inicio` · `test_desenlace_de_cita_pasada_y_estado_final` · `test_profesional_registra_desenlace_solo_de_sus_citas` | ✅ |
| RF13 | Máquina de estados | Trigger `trg_cita_transicion_estado` | `test_motor::test_trigger_rechaza_transicion_desde_estado_final` · `test_ciclo_cita` (estados finales) | ✅ |
| RF14 | Registrar y actualizar pacientes | `/pacientes` | `test_aislamiento::test_clinica_id_en_el_cuerpo_no_tiene_efecto` (alta) · `test_auditoria::test_lectura_y_actualizacion_de_paciente_registran_auditoria` (actualización) | ✅ |
| RF15 | Nota clínica | `/citas/{id}/nota` | `test_motor::test_nota_solo_en_cita_atendida_y_del_profesional_de_la_cita` · `test_auditoria::test_lectura_de_nota_clinica_registra_auditoria` (lectura) | ⚠️ parcial |
| RF16 | Historial del paciente | `GET /pacientes/{id}/citas` | `test_aislamiento::test_acceso_directo_por_id_ajeno_es_404` · `test_ciclo_cita::test_desenlace_de_cita_pasada_y_estado_final` | ✅ |
| RF17 | Autenticación externa y autorización por rol | `auth.py` · `permisos.py` · Keycloak | `test_identidad` (6) · `test_permisos` (27) | ✅ |
| RF18 | Bitácora *append-only* de accesos | `common.auditar` · triggers y privilegios | `test_auditoria` (3) · `test_motor` | ✅ |
| RF19 | Consulta de bitácora con filtros | `GET /bitacora` | `test_auditoria::test_filtros_bitacora_y_rutas_inmutables_en_api` · `test_aislamiento::test_bitacora_solo_muestra_la_propia_clinica` | ✅ |
| RF20 | Agenda del día (profesional y clínica) | `GET /agenda` | `test_carrera` (cuenta las citas vigentes por la agenda) | ✅ |
| RF21 | Conteo de citas por estado | `GET /citas/conteo/por-estado` | _Pendiente_ | ⏳ |
 
### 13.2 Invariantes
 
| Invariante | Mecanismo | Prueba(s) | Estado |
|---|---|---|---|
| I1 · Sin solape de citas del profesional | Exclusion constraint | `test_carrera` (3 pruebas: 10 rondas con 2 clientes, 8 clientes simultáneos, reprogramaciones concurrentes) | ✅ |
| I2 · Sin solape de citas del paciente | Exclusion constraint | `test_ciclo_cita::test_paciente_no_puede_tener_dos_citas_solapadas_I2` | ✅ |
| I3 · Dentro del horario y fuera de bloqueos | Trigger `trg_cita_valida_agenda` | `test_horarios_bloqueos` (4) · `test_ciclo_cita::test_reserva_invalida_es_422` | ✅ |
| I4 · Duración fijada por el servicio | Trigger `trg_cita_fin_por_servicio` | `test_servicios_duracion` (2) · `test_ciclo_cita::test_reservar_concedida_y_duracion_la_fija_el_servicio` | ✅ |
| I5 · Aislamiento entre clínicas | Identidad + guarda + FK compuestas + roles | `test_aislamiento` (7) · `test_tenancy` (4) · `test_motor` (FK compuesta, `clinica_id` inmutable) | ✅ |
| I6 · Bitácora inmutable | Privilegios + triggers | `test_motor` (bitácora, 9 combinaciones + lectura) · `test_auditoria::test_filtros_bitacora_y_rutas_inmutables_en_api` | ✅ |
| I7 · Liberación inmediata del espacio | Estado + invalidación tras *commit* | `test_cache::test_cancelar_libera_el_espacio_de_inmediato` · `test_ciclo_cita::test_reprogramar_cancelar_y_estados_finales` | ✅ |
| I8 · Disponibilidad coherente con la base | Invalidación por versión | `test_cache` (4) · `test_cache_disponibilidad` (3) | ✅ |

---

## 14. Criterios de aceptación

Siete comprobaciones deciden si la etapa funciona; todas se ejecutan sobre el repositorio recién clonado.

| # | Criterio | Cómo verificarlo | Estado |
|---|---|---|---|
| 1 | **Levanta solo.** `docker compose up` deja el sistema operativo y poblado | [§5](../README.md#5-inicio-rápido) | Completa |
| 2 | **El ciclo de la cita se cumple.** Reservar, reprogramar, cancelar y registrar desenlace funcionan con los códigos declarados; una transición no permitida se rechaza | [§11.4](api.md#114-endpoints) · [§14](testing/README.md#15-pruebas) | Completa |
| 3 | **La identidad se exige y se respeta.** Sin token `401`; token de otro rol `403`; token válido del rol adecuado funciona | [§14.4 c](testing/README.md#c-pruebas-de-identidad-rf17) | Completa |
| 4 | **El aislamiento se sostiene.** Una sesión de una clínica no obtiene datos de otra por ninguna ruta, incluidas las de listado con parámetros manipulados | [§14.4 b](testing/README.md#b-pruebas-de-aislamiento-i5) | Completa|
| 5 | **La caché no miente.** Consultar, reservar un espacio devuelto y volver a consultar lo muestra ya tomado, sin esperar a ninguna expiración | [§14.4 d](testing/README.md#d-prueba-de-la-caché-i8) | Completa |
| 6 | **La carrera tiene una sola ganadora.** La prueba de concurrencia es reproducible y arroja exactamente una reserva concedida | [§14.4 a](testing/README.md#a-prueba-de-carrera-i1) | Completa |
| 7 | **Las pruebas corren.** El comando documentado ejecuta las unitarias y las de integración, y todas pasan | [§14.1](testing/README.md#151-cómo-ejecutar-las-pruebas) | Completa |

---

## 15. Etapa 2: matriz requisito–prueba–evidencia

Los códigos `E2` y `CA` son los del enunciado de la Etapa 2. Una fila `Parcial` significa que hay implementación y alguna prueba, pero falta el caso que el requisito nombra; una fila `Sin prueba automatizada identificada` significa que la funcionalidad existe y se puede comprobar a mano, pero no hay un test que la ejerza.

### 15.1 Requisitos E2

| Requisito | Implementación | Prueba | Evidencia | Estado |
|---|---|---|---|---|
| **E2-1** Esquema de extracción de citas y dimensiones, con versión monotónica por cita | `ESQUEMA_CITA` en `analytics/etl/extract.py`; `version`/`cambio_seq` y trigger en `database/migrations/V4__etl.sql` | `test_extract.py` (extracción de una cita modificada) | [`docs/analytics/etl-extract.md`](analytics/etl-extract.md), [`docs/database/model.md`](database/model.md) | Cubierto |
| **E2-2** Selección incremental, ventana, desempates y concurrencia | `cambio_seq > :desde` + `fn_etl_bloquear_origen()` + `pg_try_advisory_lock` | `test_extract.py::test_1`…`test_3` | [`docs/analytics/etl-extract.md`](analytics/etl-extract.md#cómo-se-garantiza-una-extracción-incremental-consistente) | Cubierto |
| **E2-3** Lotes recuperables con manifiesto y estado de finalización | `extract.py` (`.tmp`, `manifiesto.json`, checkpoint atómico) | `test_extract.py::test_4a`…`test_5b` | [`docs/analytics/etl-extract.md`](analytics/etl-extract.md) | Cubierto |
| **E2-4** Carga histórica y luego incremental, sin huecos ni recargas totales | `run_etl.py`/DAG; checkpoint inicial `0`; deduplicación por versión | `test_pipeline.py::test_pipeline_completo`; `test_extract.py` | [`docs/analytics/etl-load.md`](analytics/etl-load.md) | Cubierto |
| **E2-5** Transformaciones PySpark con esquema explícito, cuarentena, deduplicación entre ejecuciones | `analytics/etl/transform.py`; reglas de cuarentena; `_asignar_sk_estable` | `test_pipeline.py`; `tests/analytics/pipeline/verificar_pipeline_completo.py` (CA3, CA5) | [`docs/analytics/etl-transform.md`](analytics/etl-transform.md) | Parcial: falta el caso de dos versiones de la misma cita dentro de un mismo lote |
| **E2-6** DAG con tareas, dependencias, reintentos, parámetros, reproceso y logs | `analytics/dags/medicitas_etl_dag.py` | `test_ca1_instalacion.py::test_2_dag_de_airflow_cargado` | [`docs/analytics/dag.md`](analytics/dag.md) | Parcial: no hay prueba automatizada de reintentos ni de reproceso por periodo |
| **E2-7** Estrella Parquet catalogada, particionada, con SK y correspondencia con el origen | `analytics/etl/load.py` (7 tablas externas, `anio_mes`); `transform.py` | `test_ca1_instalacion.py` (3, 5); `test_metastore.py` (9); `test_thrift_server.py` (8) | [`docs/analytics/warehouse.md`](analytics/warehouse.md) | Cubierto |
| **E2-8** Actualizaciones idempotentes, reconstrucción solo de particiones afectadas, publicación con gate | `load.py`, `transform.py`, `etl_estado_publicacion` | `test_pipeline.py` (CA3/CA4); `tests/analytics/pipeline/verificar_pipeline_completo.py` (12–30) | [`docs/analytics/etl-load.md`](analytics/etl-load.md), [`docs/decisions/design-decisions.md`](decisions/design-decisions.md) | Parcial: falta una prueba de versión antigua que llegue después de una nueva |
| **E2-9** Cuatro indicadores en Spark SQL y dashboard con filtros, desgloses y última carga | `analytics/sql/indicadores/*.sql`; `infra/superset/assets/` | `test_indicadores.py::test_indicadores_y_conciliacion`; verificación de los cinco gráficos en `test_superset_seguridad.py` | [`docs/analytics/indicadores.md`](analytics/indicadores.md) | Cubierto |
| **E2-10** Aislamiento, privacidad, RLS por clínica, cuentas restringidas | `infra/superset/bootstrap.py`, `superset_config.py`; extracción sin PII | `test_superset_seguridad.py` (29 verificaciones) | [`docs/analytics/seguridad.md`](analytics/seguridad.md) | Cubierto |
| **E2-11** Ejecución local reproducible, persistencia y arranque con un comando | `docker-compose.yml`, `infra/`, `warehouse_init`, `superset_init`, `superset_bootstrap` | `test_ca1_instalacion.py` (5); reinicio de Superset en `test_superset_seguridad.py` | [`README.md`](../README.md#5-inicio-rápido), [`docs/architecture.md`](architecture.md) | Cubierto |
| **E2-12** Optimización medida con datos, hardware y condiciones constantes, ≥3 ejecuciones | `tests/analytics/medir_rendimiento.py`; `scripts/medir_rendimiento.py` | Benchmark de 5 repeticiones por variante | [`docs/testing/rendimiento.md`](testing/rendimiento.md), [`docs/evidence/e2_12_resumen.json`](evidence/e2_12_resumen.json) | Cubierto |

### 15.2 Criterios de aceptación CA

| Requisito | Implementación | Prueba | Evidencia | Estado |
|---|---|---|---|---|
| **CA1** Instalación limpia, persistencia tras reiniciar Spark/Hive/Superset | Volúmenes nombrados; `warehouse_init`; `superset_bootstrap` | `test_ca1_instalacion.py` (5); reinicio de Superset en `test_superset_seguridad.py` | [`docs/testing/instalacion-limpia.md`](testing/instalacion-limpia.md) | Cubierto |
| **CA2** Recorrido real API → OLTP → warehouse, con reprogramación e identidades | `verificar_pipeline_completo.py` (1–10); API + ETL | `test_pipeline.py`; verificación manual/script de reprogramación | [`docs/testing/etl.md`](testing/etl.md), [`docs/analytics/etl-load.md`](analytics/etl-load.md) | Parcial: no hay prueba automatizada de `cita_origen_id` en una reprogramación |
| **CA3** Repetición con duplicados deja iguales hechos e indicadores | Deduplicación por `(clinica_id, cita_id)` y versión | `verificar_pipeline_completo.py` (25–30); `test_pipeline.py` | [`docs/analytics/etl-transform.md`](analytics/etl-transform.md) | Parcial: la repetición se prueba, pero no con dos versiones en el mismo lote |
| **CA4** Interrupción de extracción y publicación, sin pérdida ni lectura parcial | `.tmp` + checkpoint; gate + respaldo + recuperación | `test_extract.py` (4–5); `test_pipeline.py` (CA4); `verificar_pipeline_completo.py` (12–21) | [`docs/analytics/etl-load.md`](analytics/etl-load.md#recuperación) | Cubierto |
| **CA5** Cuarentena con motivo y una versión anterior no revierte el estado | Reglas de `transform.py`; deduplicación por versión | `verificar_pipeline_completo.py` (11, 23); `test_pipeline.py` | [`docs/analytics/etl-transform.md`](analytics/etl-transform.md) | Parcial: la cuarentena se prueba; la reversión de versión antigua no |
| **CA6** Cuatro indicadores conciliados, periodos vacíos, denominadores nulos, dashboard actualizado | `analytics/sql/indicadores/`; `esperados.json`; assets de Superset | `test_indicadores.py::test_indicadores_y_conciliacion` | [`docs/testing/indicadores.md`](testing/indicadores.md), [`docs/analytics/indicadores.md`](analytics/indicadores.md) | Cubierto |
| **CA7** Aislamiento con cuentas restringidas, RLS, SQL Lab y caché | `bootstrap.py` (RLS, roles, permisos); `NullCache` | `test_superset_seguridad.py` (29) | [`docs/testing/seguridad-superset.md`](testing/seguridad-superset.md) | Cubierto |
| **CA8** Regresión de la Etapa 1 y reproducción de la medición | Suite de backend intacta; benchmark reproducible | Backend (96), `test_carrera.py`, `test_identidad.py`, `test_aislamiento.py`; `medir_rendimiento.py` | [`docs/testing/README.md`](testing/README.md#153-resultados-de-la-ejecución), [`docs/testing/rendimiento.md`](testing/rendimiento.md) | Cubierto |

Los resultados de cada corrida y las limitaciones conocidas se registran en [`docs/testing/README.md`](testing/README.md#158-etapa-2) y en el README principal. No se declara un resultado que no esté respaldado por una salida de prueba o por los archivos de `docs/evidence/`.
