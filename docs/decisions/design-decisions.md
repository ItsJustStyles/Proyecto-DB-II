# Decisiones de diseño

## 10. Decisiones de diseño

Cada decisión se acompaña de su argumento: alternativas consideradas, qué se ganó y qué se sacrificó. El detalle completo de multi-tenancy está en [`docs/decisions/`](docs/decisions/).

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
