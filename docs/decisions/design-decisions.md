# Decisiones de diseño

## 10. Decisiones de diseño

Cada decisión se acompaña de su argumento: alternativas consideradas, qué se ganó y qué se sacrificó. El detalle completo de multi-tenancy está en [`docs/decisions/`](./).

### 10.1 Multi-tenancy: tabla compartida con columna discriminadora

Se compararon cuatro estrategias: base de datos por clínica, esquema por clínica, tabla compartida con columna discriminadora y tabla compartida con *Row-Level Security*.

| Criterio | BD por clínica | Esquema por clínica | **Columna discriminadora** | RLS |
|---|---|---|---|---|
| Fuerza del aislamiento | Muy alta | Alta | Media (depende de la aplicación) | Alta (lo aplica el motor) |
| Riesgo de fuga por error de código | Muy bajo | Bajo | Mayor | Bajo |
| Alta de una clínica | Crear y migrar una base | Crear y migrar un esquema | Insertar una fila | Insertar una fila |
| Migraciones | N veces | N veces | Una vez | Una vez |
| Conexiones y recursos | Un *pool* por base | *Pool* compartido, catálogo crece | Un *pool* compartido | Un *pool* compartido |
| Analítica de la Etapa 2 | Unir N bases | Unir N esquemas | Directa | Directa |
| Complejidad | Alta | Media | Baja | Media |

**Decisión:** columna discriminadora `clinica_id`. **Ganancia:** una sola estructura, migraciones únicas, un *pool*, y datos listos para la analítica de la Etapa 2. **Sacrificio:** el motor no corrige una consulta sin filtro, de modo que el riesgo de I5 queda en el código.

**Cómo se compensa** (defensa en profundidad):

| Capa | Mecanismo | Dónde |
|---|---|---|
| Identidad | La clínica sale de la fila `usuario` (vía `sub`), nunca de la petición. Los modelos Pydantic ignoran un `clinica_id` enviado en el cuerpo, y las rutas no lo declaran como parámetro. | `auth.py`, `schemas.py` |
| Acceso a datos | Toda consulta de negocio pasa por `Tx`, que **exige** el marcador `%(clinica_id)s` en el SQL (si falta, `TenantGuardError`) y **sobrescribe** cualquier valor que el llamador intente pasar. | `tenancy.py`, `db.py` |
| Integridad referencial | Claves foráneas **compuestas** `(clinica_id, id)`: la base impide que una cita de A referencie un paciente de B. | `V1__init.sql` |
| Privilegios | Roles de base de datos de mínimo privilegio y `UPDATE` por columnas: ningún rol puede cambiar el `clinica_id` de una fila existente. | `V1__init.sql` |
| Verificación | Pruebas automatizadas de fuga con intentos deliberados de romper el aislamiento. | [§14](../testing/README.md#15-pruebas) |

> La guarda de `tenancy.py` es una barrera contra el olvido, no un analizador semántico de SQL. Por eso la complementan las demás capas.

#### ¿Se utiliza Row-Level Security (RLS)?

**No.** El proyecto no define políticas RLS (`ENABLE ROW LEVEL SECURITY` / `CREATE POLICY`) en ninguna tabla. Se evaluó y se descartó (ver la comparación anterior) por la complejidad de fijar la clínica de la sesión en cada transacción y de mantener políticas por tabla.

Consecuencias que se asumen de forma explícita:

- **El motor no filtra filas por clínica.** La separación entre clínicas la garantiza la aplicación, que toma `clinica_id` de la identidad validada e inyecta el filtro en toda consulta de negocio. El motor aporta únicamente las claves foráneas compuestas y los privilegios por rol y por columna.
- **Los roles de base de datos limitan tablas y columnas, no filas.** Por ejemplo, `db_profesional` puede leer `cita`, pero el motor no impide que lea citas de otro profesional de su misma clínica.
- **"Solo los propios" del profesional** (horarios, bloqueos, desenlace y notas de citas propias) se aplica en la capa de acceso (`exigir_profesional_propio`, `mi_profesional_id`), no en el motor.
- **Riesgo residual:** un error en la capa de acceso podría exponer datos. Se mitiga con la guarda de `Tx`, las claves foráneas compuestas y las pruebas de fuga de [§14.4 b](../testing/README.md#b-pruebas-de-aislamiento-i5).

### 10.2 Transacciones y concurrencia

| Aspecto | Decisión |
|---|---|
| Nivel de aislamiento | `READ COMMITTED`, fijado explícitamente en cada transacción (`SET TRANSACTION ISOLATION LEVEL`). |
| Quién arbitra la carrera por un espacio | La *exclusion constraint* `ex_cita_profesional_sin_solape` (I1), no la aplicación. Evita el patrón *check-then-insert*. |
| Reserva (RF9) | Un único `INSERT` en una transacción. `23P01` → `409 ESPACIO_TOMADO` (o `409 PACIENTE_OCUPADO` si el que choca es I2). |
| Reprogramación (RF10) | En **una** transacción: bloquea la cita (`SELECT … FOR UPDATE`), la pasa a `REPROGRAMADA` e inserta la nueva. Si la inserción falla, todo se revierte y la cita original sigue vigente: nunca queda duplicada ni con los dos espacios ocupados. |
| Cancelación y desenlace | `SELECT … FOR UPDATE` antes de cambiar el estado, para serializar cambios concurrentes sobre la misma cita. |
| *Deadlock* y serialización | Se reintentan `40P01` y `40001` hasta `MAX_RETRIES` veces con espera aleatoria creciente (*jitter*). Agotados los reintentos: `503 REINTENTAR`. |
| Efectos secundarios | La invalidación de caché se ejecuta **después del *commit*** (`tras_commit`); un fallo ahí nunca revierte una operación ya confirmada. |

**Por qué `READ COMMITTED` y no un nivel más alto.** La corrección de las operaciones críticas no depende del aislamiento de la transacción sino de restricciones declarativas del motor (exclusion constraints, claves foráneas, triggers), que se evalúan sobre el estado confirmado. Subir a `SERIALIZABLE` añadiría fallos de serialización sin ganar garantías adicionales sobre I1 e I2.

### 10.3 Caché de disponibilidad (Redis)

La consulta de espacios (RF7) es la más frecuente, por lo que se sirve desde Redis. **PostgreSQL sigue siendo la fuente de verdad**: Redis nunca se usa como almacén primario.

| Aspecto | Diseño |
|---|---|
| Clave | `disp:{clinica}:{profesional}:{fecha}:{servicio}:p{ver_prof}:d{ver_dia}` |
| Alcance de una entrada | Los espacios de **un** profesional, **una** fecha local de la clínica y **un** servicio (la duración del servicio cambia los espacios). La clínica forma parte de la clave: no hay entradas compartidas entre *tenants*. |
| Invalidación | **Por versión**, no por expiración. Dos contadores: `ver:dia:{clínica}:{prof}:{fecha}` (cambia al reservar, cancelar, reprogramar o registrar desenlace) y `ver:prof:{clínica}:{prof}` (cambia al editar horarios, bloqueos o servicios del profesional). |
| Orden de operaciones | El lector lee las versiones **antes** de consultar la base; el escritor hace `INCR` **después** del *commit*. Un lector con datos anteriores al *commit* guarda su resultado bajo la versión vieja, que nadie vuelve a pedir. |
| Resultado | Una reserva concedida invalida de inmediato toda copia previa de esa agenda (**I8**) sin esperar a que expire ninguna entrada. El TTL solo limpia llaves huérfanas. |
| Falla de Redis | Se responde desde la base: la caché nunca puede dar una respuesta falsa. |
| Filtrado temporal | El resultado se cachea sin depender de la hora actual; los espacios ya pasados se descartan al servir la respuesta. |

**Medición antes y después de introducir la caché:** ver [§14.5](../testing/README.md#155-medición-de-la-caché)._

### 10.4 Protección de datos y auditoría

**Roles de base de datos (mínimo privilegio).** Cuatro roles `NOLOGIN`, uno por rol del dominio. La aplicación activa el que corresponde con `SET LOCAL ROLE` al inicio de cada transacción, de modo que el motor, y no solo la aplicación, limita lo que cada perfil puede hacer.

| Rol de BD | Corresponde a | Privilegios principales |
|---|---|---|
| `db_plataforma` | Administrador de plataforma | Solo puede ejecutar `crear_clinica(...)` y leer catálogos y `clinica`. Sin acceso a pacientes, citas, notas ni bitácora. |
| `db_admin_clinica` | Administrador de clínica | `SELECT`/`INSERT` y `UPDATE` por columnas sobre usuarios, profesionales, servicios, pacientes y citas; gestión de horarios y bloqueos; `SELECT`/`INSERT` en bitácora. **Sin acceso a `nota_clinica`.** |
| `db_recepcion` | Recepción | `SELECT`/`INSERT` y `UPDATE` por columnas sobre pacientes y citas; lectura de la configuración de agenda; `INSERT` en bitácora. **Sin acceso a `nota_clinica`.** |
| `db_profesional` | Profesional de salud | Lectura de citas, pacientes y agenda; gestión de horarios y bloqueos; cambio de estado de citas; lectura y escritura de `nota_clinica`; `INSERT` en bitácora. |

Ningún rol tiene `DELETE` ni `TRUNCATE` sobre tablas de datos clínicos (las bajas son lógicas). La alta de una clínica y de su primer administrador se hace con la función `crear_clinica(...)`, `SECURITY DEFINER`, en una sola transacción; el administrador de plataforma no puede hacer `INSERT` directo en `usuario`.

**Bitácora *append-only* (I6), protegida en el motor.** Doble barrera:

1. **Privilegios.** Ningún rol recibe `UPDATE`, `DELETE` ni `TRUNCATE` sobre `bitacora_auditoria`. Solo el administrador de clínica puede leerla.
2. **Triggers.** `trg_bitacora_no_update_delete` y `trg_bitacora_no_truncate` rechazan la operación aunque, por error, se otorgara el permiso en el futuro.

Cada registro de auditoría se inserta **dentro de la misma transacción** que el acceso auditado: si el acceso se revierte, el registro también, y no puede existir un acceso sin su huella.

| Acción auditada | `accion` | `entidad` |
|---|---|---|
| Crear paciente | `CREACION` | `PACIENTE_CONTACTO` |
| Leer el detalle de un paciente (incluye teléfono y correo) | `LECTURA` | `PACIENTE_CONTACTO` |
| Actualizar un paciente, **solo si cambia teléfono o correo** | `ACTUALIZACION` | `PACIENTE_CONTACTO` |
| Crear, editar o leer una nota clínica | `CREACION` / `ACTUALIZACION` / `LECTURA` | `NOTA_CLINICA` |

El listado de pacientes (`GET /pacientes`) **no** devuelve datos de contacto, por lo que no genera registros.

### 10.5 Cómo se garantiza cada invariante

| Invariante | Mecanismo principal | Capa |
|---|---|---|
| **I1.** Un profesional nunca tiene dos citas vigentes solapadas | `EXCLUDE USING gist` `ex_cita_profesional_sin_solape` (parcial: `estado_id = 1`) | Motor |
| **I2.** Un paciente nunca tiene dos citas vigentes solapadas | `EXCLUDE USING gist` `ex_cita_paciente_sin_solape` | Motor |
| **I3.** Toda cita vigente cae dentro del horario y fuera de los bloqueos | Trigger `trg_cita_valida_agenda` (zona horaria de la clínica); además valida profesional activo y servicio habilitado | Motor |
| **I4.** La duración la determina el servicio | Trigger `trg_cita_fin_por_servicio` calcula `fin = inicio + duracion_min` e ignora cualquier `fin` enviado | Motor |
| **I5.** Ningún dato de una clínica es accesible desde otra | Identidad → clínica, guarda `Tx`, claves foráneas compuestas, roles de BD, pruebas de fuga | Aplicación + motor |
| **I6.** La bitácora no admite modificación ni borrado | Privilegios + triggers `BEFORE UPDATE/DELETE/TRUNCATE` | Motor |
| **I7.** Cancelar o reprogramar libera el espacio de inmediato | La cita sale de `estado_id = 1` en la misma transacción; invalidación de caché tras el *commit* | Motor + aplicación |
| **I8.** La disponibilidad nunca contradice la base, ni desde la caché | Invalidación por versión en la clave de caché | Aplicación |

Otras reglas de integridad en el motor: máquina de estados de la cita (RF13), desenlace solo pasada la hora de inicio (RF12), cancelación con motivo y autor obligatorios (`ck_cita_cancelacion`), nota clínica solo sobre cita `ATENDIDA` y escrita por el profesional de la cita (RF15), el usuario de un profesional debe tener rol `PROFESIONAL`, y la especialidad del profesional debe coincidir con la del servicio.

### 10.6 Índices

Cada índice sirve una consulta concreta. Las *exclusion constraints* de `cita` y `horario_atencion` crean además sus propios índices GiST.

| Índice | Tabla | Columnas | Consulta que sirve |
|---|---|---|---|
| `ix_cita_prof_inicio` | `cita` | `(profesional_id, inicio)` parcial `WHERE estado_id = 1` | Disponibilidad (RF7, RF8) y agenda del profesional (RF20) |
| `ix_cita_clinica_inicio` | `cita` | `(clinica_id, inicio)` | Agenda de la clínica (RF20) y conteo por estado (RF21) |
| `ix_cita_paciente_inicio` | `cita` | `(paciente_id, inicio)` | Historial del paciente (RF16) |
| `ix_horario_prof_dia` | `horario_atencion` | `(profesional_id, dia_semana)` | Bloques del profesional en un día (RF7) |
| `ix_bloqueo_prof_rango` | `bloqueo_agenda` | GiST `(profesional_id, tstzrange(inicio, fin))` | Bloqueos de una fecha y conflictos (RF6, RF7) |
| `ix_paciente_busqueda` | `paciente` | `(clinica_id, apellidos, nombre)` | Búsqueda de pacientes (RF14) |
| `ix_bitacora_clinica_fecha` | `bitacora_auditoria` | `(clinica_id, ocurrido_en)` | Bitácora por rango de fechas (RF19) |
| `ix_bitacora_paciente` | `bitacora_auditoria` | `(clinica_id, paciente_id)` | Bitácora por paciente (RF19) |
| `ix_bitacora_usuario` | `bitacora_auditoria` | `(clinica_id, usuario_id)` | Bitácora por usuario (RF19) |

**Plan de ejecución que justifica los índices (`EXPLAIN ANALYZE` de RF7):** _ver [§14.6](../testing/README.md#156-índices-y-planes-de-ejecución)._

### 10.7 Extracción incremental con `cambio_seq` y bloqueo compartido

**Contexto.** El ETL no puede leer el OLTP mientras la aplicación escribe, ni volver a leer todo el histórico en cada corrida.

**Decisión.** `cita` lleva `version` y `cambio_seq`. Un trigger `BEFORE INSERT OR UPDATE` asigna `version = 1` en altas y `OLD.version + 1` en cambios, y `cambio_seq = nextval('cita_cambio_seq')` siempre. La extracción abre una transacción de control, ejecuta `fn_etl_bloquear_origen()` (`LOCK TABLE cita, clinica, profesional, servicio IN SHARE MODE`) y lee la ventana `cambio_seq > :desde` antes de hacer `commit`. El `SHARE` permite lecturas concurrentes y bloquea escrituras hasta el fin de la transacción.

**Alternativas descartadas.** (a) `actualizada_en > :desde`: dos escrituras en el mismo instante pueden dejar fuera una fila o duplicar otra; además `actualizada_en` no cambia si un `UPDATE` escribe el mismo valor. (b) Leer todo el histórico en cada corrida: correcto pero O(histórico) y sin ventana reproducible. (c) `SELECT ... FOR UPDATE` o bloqueo exclusivo: detendría también las lecturas de la aplicación. (d) Captura lógica (CDC): infraestructura que no aporta valor en esta etapa.

**Consecuencias.** Las escrituras al OLTP se pausan durante la lectura de la ventana (segundos, no minutos). Un `UPDATE` que no cambia valores también consume una versión; es correcto, solo genera trabajo extra. `cambio_seq` es global, no por clínica: la ventana mezcla clínicas y el ETL las separa después. El índice `ix_cita_cambio_seq` mantiene la consulta acotada.

### 10.8 Publicación atómica con `.tmp`, manifiesto y renombrado

**Contexto.** Un proceso que muere a mitad de escritura no puede dejar un lote a medio publicar ni un checkpoint que afirme que se publicó algo incompleto.

**Decisión.** Cada etapa escribe en `<lote>.tmp`, escribe su manifiesto y solo entonces renombra el directorio a `lote_*`. Los archivos de estado y checkpoint se escriben en `.tmp` y se reemplazan con `os.replace`. Un lote solo es visible para la etapa siguiente cuando su manifiesto dice `COMPLETO` o `LISTO_PARA_PUBLICAR`.

**Alternativas descartadas.** (a) Escribir directo en el destino: un fallo deja archivos huérfanos indistinguibles de un lote válido. (b) Marcar el manifiesto al final sin renombrar: el lector tendría que tolerar directorios parciales. (c) Base de datos de estado: añade una dependencia para un problema que el sistema de archivos ya resuelve.

**Consecuencias.** Un fallo deja un `.tmp` y el checkpoint sin avanzar; la siguiente corrida limpia y repite la ventana. Hay trabajo repetido, nunca pérdida ni duplicación. El renombrado es atómico dentro del mismo volumen (`etl_datos`). No hay *lock* de directorio entre procesos: el `pg_try_advisory_lock` de la extracción y el `max_active_runs = 1` del DAG evitan corridas simultáneas en el uso previsto.

### 10.9 Idempotencia por `(clinica_id, cita_id)`, versión y reconstrucción de partición

**Contexto.** Una cita puede cambiar varias veces dentro de una ventana o entre ventanas, y una reprogramación puede moverla de mes. Reprocesar un lote no puede duplicar filas ni revertir una versión más nueva.

**Decisión.** El grano de `fact_cita` es `(clinica_id, cita_id)`. La transformación deduplica por esa clave quedándose con `version` y `cambio_seq` más altos. Para publicar, detecta los `anio_mes` del lote y también los meses donde ya existían esas citas, lee el warehouse anterior de esas particiones, lo une con el lote y vuelve a deduplicar. Después reemplaza la partición completa.

**Alternativas descartadas.** (a) `INSERT` incremental sin deduplicar: duplica y deja dos versiones visibles. (b) `MERGE`/`UPSERT` sobre Parquet: no existe en el formato ni en el catálogo. (c) Borrar y reescribir todo el warehouse: correcto pero O(histórico) por corrida. (d) Guardar historial de versiones (SCD2 del hecho): el caso de uso pide el estado vigente, no la evolución.

**Consecuencias.** Reprocesar el mismo lote produce el mismo resultado. Una versión antigua que llegue tarde no pisa a una nueva. El costo es reconstruir la partición completa, aceptable con el volumen actual y proporcional al mes. No se puede auditar la evolución de una cita en el warehouse; para eso está la bitácora del OLTP.

### 10.10 Publicación con respaldo, gate de consultas y recuperación

**Contexto.** Reemplazar particiones no es una operación atómica a nivel de directorio: entre la primera y la última escritura el warehouse puede estar incompleto, y una consulta concurrente lo vería.

**Decisión.** Antes de tocar datos, `load.py` copia a `/datos/warehouse/.backup_<lote>/` las dimensiones, las particiones afectadas y `etl_control_cargas`. Luego cierra el gate (`etl_estado_publicacion.consultas_habilitadas = 0`, estado `PUBLICANDO`) y los cuatro indicadores (más la marca de última carga) filtran por `max(consultas_habilitadas) = 1`. Publica dimensiones y particiones, registra la carga y reabre el gate en `DISPONIBLE`. Si falla, deja `FALLIDO_BLOQUEADO` y el respaldo; la siguiente ejecución restaura y reabre el gate.

**Alternativas descartadas.** (a) Publicar sin gate: una consulta puede leer una dimensión nueva con particiones viejas. (b) Bloquear el catálogo: afecta a todo el warehouse y no distingue consultas. (c) Copia completa del warehouse antes de cada lote: garantiza lo mismo con mucho más espacio y tiempo. (d) *Blue/green* de directorios: elegante, pero el catálogo Hive apunta a una ruta fija y habría que actualizarlo también.

**Consecuencias.** Mientras se publica, el dashboard muestra “sin datos” en lugar de datos mezclados. La recuperación es automática al reintentar, pero **nadie la dispara sola**: sin un `load.py` posterior, el gate queda cerrado hasta que alguien lo ejecute. El respaldo ocupa el tamaño de las particiones afectadas, no del warehouse entero, y se borra al terminar bien. Si el respaldo desaparece antes de recuperar, hay que reconstruir el warehouse; el sistema lo detecta y falla de forma explícita.

### 10.11 SCD Tipo 1 con clave sustitutiva estable, foto completa y `anio_mes` local

**Contexto.** Las dimensiones cambian poco (nombre, especialidad, estado activo). El hecho necesita claves estables y una fecha de partición coherente con el negocio.

**Decisión.** Las dimensiones son SCD Tipo 1: se conserva la misma `*_sk` y se actualiza el atributo. Las claves sustitutivas nuevas se asignan de forma determinista por encima del máximo actual, ordenadas por clave de negocio. Las dimensiones se reconstruyen completas en cada publicación. `fact_cita` se particiona por `anio_mes` calculado sobre la **fecha local de atención** (`dim_clinica.zona_horaria`), con dos roles de `dim_fecha`: fecha de inicio y fecha de creación.

**Alternativas descartadas.** (a) SCD Tipo 2: guarda historia de la dimensión, pero los indicadores piden el valor vigente y añade joins por rango. (b) `SERIAL` o `IDENTITY` en Parquet: no existe; la asignación determinista evita que dos publicaciones generen claves distintas para la misma fila. (c) Particionar por UTC: una cita nocturna caería en el mes equivocado para la clínica. (d) Una dimensión de fecha por rol: duplica una tabla pequeña sin ganancia.

**Consecuencias.** Un cambio de nombre de profesional reescribe la historia: todos los hechos pasados muestran el nombre actual. Es una decisión consciente de simplicidad; si se necesitara “cómo se llamaba en el momento de la cita”, habría que pasar a SCD2. La reconstrucción completa de dimensiones es barata por su tamaño. La zona horaria por clínica permite que dos clínicas agrupen el mismo instante en meses distintos, que es lo correcto para su operación.

### 10.12 Superset con OIDC, RLS por clínica y caché deshabilitada

**Contexto.** El warehouse no tiene RLS de motor: Spark Thrift no aplica las políticas de PostgreSQL. El dashboard debe aislar clínicas sin duplicar la lógica en cada gráfico.

**Decisión.** Superset usa OIDC contra Keycloak, sin usuarios locales con contraseña. Los grupos del *realm* se mapean a roles (`Admin`, `Gamma` + `Base` + `Clinica_N`). `superset_bootstrap` crea para cada dataset cinco reglas con el mismo `group_key`: `1 = 0` para `Base` y `clinica_id = N` para `Clinica_N`; se combinan con OR. Las cuentas de clínica solo reciben los cinco datasets del dashboard, sin `can_read` sobre `Database` ni SQL Lab. Todas las cachés son `NullCache`.

**Alternativas descartadas.** (a) Usuarios locales: otra credencial que rotar y otro lugar donde vive la identidad. (b) Filtrar por clínica en cada gráfico: una consulta nueva puede olvidarlo. (c) RLS en Spark Thrift: no existe una política equivalente y `auth=NONE` no identifica usuario. (d) Caché con clave por usuario: correcta en teoría, fácil de romper al añadir una consulta o un *endpoint*.

**Consecuencias.** El aislamiento depende de que toda consulta pase por Superset; el acceso directo a Thrift lo salta. Sin caché, cada vista vuelve a consultar Spark, lo que es aceptable en local y honesto en evaluación. La clínica 3 tiene roles y reglas pero no usuario ni datos: demuestra el mecanismo, no un caso de uso real. La RLS de Superset no sustituye a la de PostgreSQL; son capas distintas para planos distintos.

### 10.13 Airflow orquestando con `docker exec` y el socket del host

**Contexto.** Airflow debe ejecutar PySpark, pero la imagen de Airflow no incluye el entorno de `medicitas-analytics:4.3.0`. Replicarlo dentro del contenedor de Airflow duplicaría dependencias y tamaño.

**Decisión.** El DAG `medicitas_etl_diario` usa `BashOperator` con `docker exec medicitas_etl_runner python ...`. Airflow monta `/var/run/docker.sock` y descarga la CLI de Docker al arrancar. El contenedor de trabajo tiene un nombre fijo (`medicitas_etl_runner`) y el DAG usa `max_active_runs = 1` y `SequentialExecutor`.

**Alternativas descartadas.** (a) Instalar PySpark en la imagen de Airflow: imagen más pesada, versiones duplicadas y un segundo entorno que mantener. (b) `KubernetesPodOperator` o `DockerOperator`: más correcto en producción, pero exige un clúster o un *daemon* accesible y no aporta en local. (c) `SSHOperator` al host: otra credencial y otro puerto. (d) Un `cron` del host: pierde la interfaz, los reintentos y la bitácora del DAG.

**Consecuencias.** Airflow queda acoplado al nombre del contenedor y al socket de Docker: renombrar `medicitas_etl_runner`, no levantar `etl-worker` o no montar el socket rompe el DAG. El socket da a Airflow control efectivo sobre Docker; es aceptable solo en un equipo local de evaluación. En producción correspondería un ejecutor nativo (Kubernetes, Celery con imágenes propias) sin acceso al socket del host. `SequentialExecutor` limita a una tarea a la vez, suficiente para un DAG diario.
