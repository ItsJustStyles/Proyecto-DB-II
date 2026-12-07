# Contrato de la API y matriz de permisos

## 11. Contrato de la API

- **URL base:** `http://localhost` (el gateway nginx publica el puerto `80`; `GATEWAY_PORT` puede cambiarlo)
- **Prefijo:** `/api/v1` (excepto `/health`)
- **Formato:** JSON. Las fechas con hora se envían en ISO 8601 **con zona horaria** (por ejemplo `2026-12-01T08:00:00-06:00`); una fecha-hora sin zona es rechazada con `422`.
- **Autenticación:** `Authorization: Bearer <access_token>` en todas las rutas salvo `/health`.
- **Login y refresh:** `POST /api/v1/auth/login` recibe usuario y contraseña y devuelve `access_token` + `refresh_token`; `POST /api/v1/auth/refresh` renueva el par. El detalle está en [authentication.md](authentication.md).
- **Documentación interactiva:** `/docs` (Swagger UI) y `/redoc`.
- **Paginación:** donde aplica, `limit` y `offset`.

### 11.1 Formato de error

Todo error devuelve el mismo cuerpo:

```json
{
  "detail": {
    "codigo": "ESPACIO_TOMADO",
    "mensaje": "El espacio ya fue tomado por otra cita del profesional"
  }
}
```

La excepción son los errores de validación de formato de FastAPI (`422`), cuyo `detail` es una lista de errores de campo. El servicio **no se interrumpe** ante una entrada mal formada ni ante un recurso inexistente: responde con el código que corresponde y permanece operativo. Los errores inesperados devuelven `500 ERROR_INTERNO` sin filtrar detalles internos.

### 11.2 Catálogo de códigos de error

| HTTP | Código | Significado |
|---|---|---|
| 401 | `NO_AUTENTICADO` | Falta el token, es inválido o expiró |
| 403 | `USUARIO_NO_REGISTRADO` | El usuario no existe en la base o está inactivo |
| 403 | `ROL_NO_AUTORIZADO` | El token no lleva el rol que el usuario tiene en la base |
| 403 | `SIN_PERMISO` | El rol no puede realizar la operación (o recurso ajeno a un profesional) |
| 404 | `NO_ENCONTRADO` | El recurso no existe **en esta clínica** (no se distingue de uno de otra clínica) |
| 409 | `ESPACIO_TOMADO` | El profesional ya tiene una cita vigente en ese intervalo (I1) |
| 409 | `PACIENTE_OCUPADO` | El paciente ya tiene una cita vigente en ese intervalo (I2) |
| 409 | `HORARIO_SOLAPADO` | El bloque horario se solapa con otro del mismo profesional |
| 409 | `TRANSICION_INVALIDA` | Cambio de estado no permitido (RF12, RF13) |
| 409 | `CITA_NO_ATENDIDA` | La nota solo se adjunta a una cita atendida |
| 409 | `DUPLICADO` | Ya existe un registro con esos datos (restricción `UNIQUE`) |
| 409 | `AUTOBAJA` | Un administrador no puede darse de baja a sí mismo |
| 409 | `CONFLICTO` | Solapamiento no clasificado |
| 422 | `CITA_INVALIDA` | La cita no cumple el horario, el bloqueo, el servicio habilitado o debe iniciar en el futuro |
| 422 | `DATO_INVALIDO` | Dato fuera de rango, nulo o con formato incorrecto |
| 422 | `REFERENCIA_INVALIDA` | Una referencia no existe en esta clínica |
| 422 | `SERVICIO_NO_HABILITADO` | El profesional no atiende ese servicio |
| 422 | `RANGO_INVALIDO` / `RANGO_EXCESIVO` | Rango de fechas incoherente o mayor a 31 días |
| 422 | `SIN_CAMBIOS` | Un `PATCH` sin campos para actualizar |
| 503 | `REINTENTAR` | Conflicto transitorio (*deadlock*/serialización) tras agotar reintentos |
| 503 | `PROVEEDOR_NO_DISPONIBLE` | No se pudo validar el token contra Keycloak |
| 500 | `ERROR_INTERNO` | Error inesperado |

### 11.3 Resultados de la reserva (RF9)

La reserva distingue sus tres desenlaces:

| Desenlace | HTTP | Código |
|---|---|---|
| Concedida | `201 Created` | — (devuelve la cita) |
| Espacio ya tomado | `409 Conflict` | `ESPACIO_TOMADO` (o `PACIENTE_OCUPADO`) |
| Solicitud inválida | `422 Unprocessable Entity` | `CITA_INVALIDA`, `DATO_INVALIDO`, `REFERENCIA_INVALIDA` |

### 11.4 Endpoints

**Roles:** `AP` administrador de plataforma · `AC` administrador de clínica · `RE` recepción · `PR` profesional.
Las respuestas exitosas se indican entre paréntesis; todas las rutas protegidas pueden además devolver `401` y `403`.

#### Operación

| Método | Ruta | Descripción | Roles | Éxito |
|---|---|---|---|---|
| GET | `/health` | Estado del servicio (público) | — | 200 |

#### Administración (RF1–RF4)

| Método | Ruta | Descripción | Roles | Éxito | Errores específicos |
|---|---|---|---|---|---|
| POST | `/api/v1/clinicas` | **RF1.** Alta de clínica con su primer administrador | AP | 201 | 409 `DUPLICADO`, 422 |
| GET | `/api/v1/clinicas` | Lista de clínicas | AP | 200 | — |
| POST | `/api/v1/usuarios` | **RF2.** Alta de usuario en la clínica del administrador (`rol_id` ∈ {2, 3, 4}) | AC | 201 | 409 `DUPLICADO`, 422 |
| GET | `/api/v1/usuarios` | Usuarios de la clínica | AC | 200 | — |
| PATCH | `/api/v1/usuarios/{usuario_id}` | **RF2.** Cambio de rol, nombre o baja lógica | AC | 200 | 404, 409 `AUTOBAJA`, 422 |
| GET | `/api/v1/especialidades` | Catálogo global de especialidades | AC, RE, PR | 200 | — |
| POST | `/api/v1/servicios` | **RF3.** Alta de servicio | AC | 201 | 409 `DUPLICADO`, 422 |
| GET | `/api/v1/servicios` | Catálogo de servicios de la clínica | AC, RE, PR | 200 | — |
| PATCH | `/api/v1/servicios/{servicio_id}` | **RF3.** Modificar servicio (no altera citas ya agendadas) | AC | 200 | 404, 422 |
| POST | `/api/v1/profesionales` | **RF4.** Alta de profesional ligado a un usuario con rol `PROFESIONAL` | AC | 201 | 409, 422 |
| GET | `/api/v1/profesionales` | Profesionales con los servicios que atienden | AC, RE, PR | 200 | — |
| PATCH | `/api/v1/profesionales/{profesional_id}` | **RF4.** Modificar profesional o baja lógica | AC | 200 | 404, 422 |
| POST | `/api/v1/profesionales/{profesional_id}/servicios` | **RF4.** Habilita un servicio para el profesional | AC | 201 | 409 `DUPLICADO`, 422 |
| DELETE | `/api/v1/profesionales/{profesional_id}/servicios/{servicio_id}` | **RF4.** Retira un servicio del profesional | AC | 204 | 404 |

**Ejemplo — `POST /api/v1/clinicas`**

```json
{
  "nombre": "Clínica Demo Este",
  "zona_horaria": "America/Costa_Rica",
  "admin_keycloak_sub": "00000000-0000-4000-8000-000000000031",
  "admin_nombre": "Administrador Demo Este"
}
```

El usuario administrador debe existir previamente en Keycloak; su `sub` es el vínculo con la clínica.

#### Agenda y disponibilidad (RF5–RF8)

| Método | Ruta | Descripción | Roles | Éxito | Errores específicos |
|---|---|---|---|---|---|
| POST | `/api/v1/profesionales/{id}/horarios` | **RF5.** Agrega un bloque semanal (`dia_semana` 1–7, `hora_inicio`, `hora_fin`) | AC, PR (solo los propios) | 201 | 403, 409 `HORARIO_SOLAPADO`, 422 |
| GET | `/api/v1/profesionales/{id}/horarios` | Horario semanal del profesional | AC, RE, PR | 200 | — |
| DELETE | `/api/v1/horarios/{horario_id}` | **RF5.** Elimina un bloque semanal | AC, PR (solo los propios) | 204 | 403, 404 |
| POST | `/api/v1/profesionales/{id}/bloqueos` | **RF6.** Registra un bloqueo y devuelve las citas vigentes en conflicto | AC, PR (solo los propios) | 201 | 403, 422 |
| GET | `/api/v1/profesionales/{id}/bloqueos` | Bloqueos del profesional | AC, RE, PR | 200 | — |
| GET | `/api/v1/bloqueos/{bloqueo_id}/conflictos` | **RF6.** Citas vigentes dentro del bloqueo | AC, RE, PR | 200 | 404 |
| DELETE | `/api/v1/bloqueos/{bloqueo_id}` | Elimina un bloqueo | AC, PR (solo los propios) | 204 | 403, 404 |
| GET | `/api/v1/profesionales/{id}/disponibilidad` | **RF7.** Espacios libres en una fecha. Parámetros: `fecha` (`YYYY-MM-DD`), `servicio_id` | AC, RE, PR | 200 | 404, 422 `SERVICIO_NO_HABILITADO` |
| GET | `/api/v1/disponibilidad` | **RF8.** Profesionales con espacio para un servicio en un rango. Parámetros: `servicio_id`, `desde`, `hasta` (máx. 31 días) | AC, RE, PR | 200 | 422 `RANGO_INVALIDO` / `RANGO_EXCESIVO` |

Un bloqueo retira la disponibilidad hacia adelante, pero **no cancela** las citas ya reservadas que caigan dentro de él: se devuelven en `conflictos` para que recepción las reprograme.

**Ejemplo — `GET /api/v1/profesionales/1/disponibilidad?fecha=2026-12-01&servicio_id=1`**

```json
{
  "profesional_id": 1,
  "fecha": "2026-12-01",
  "servicio_id": 1,
  "espacios": [
    { "inicio": "2026-12-01T08:00:00-06:00", "fin": "2026-12-01T08:30:00-06:00" },
    { "inicio": "2026-12-01T08:15:00-06:00", "fin": "2026-12-01T08:45:00-06:00" }
  ]
}
```

Los espacios se generan cada `SLOT_STEP_MIN` minutos dentro de cada bloque horario, con la duración del servicio, descartando los que chocan con citas vigentes o bloqueos, y los que ya pasaron.

#### Ciclo de vida de la cita (RF9–RF13, RF20, RF21)

| Método | Ruta | Descripción | Roles | Éxito | Errores específicos |
|---|---|---|---|---|---|
| POST | `/api/v1/citas` | **RF9.** Reservar una cita | AC, RE | 201 | 409 `ESPACIO_TOMADO` / `PACIENTE_OCUPADO`, 422 `CITA_INVALIDA` |
| POST | `/api/v1/citas/{cita_id}/reprogramar` | **RF10.** Reprogramar una cita vigente (atómico) | AC, RE | 201 | 404, 409 `TRANSICION_INVALIDA` / `ESPACIO_TOMADO`, 422 |
| POST | `/api/v1/citas/{cita_id}/cancelar` | **RF11.** Cancelar (registra motivo y usuario) | AC, RE | 200 | 404, 409 `TRANSICION_INVALIDA` |
| POST | `/api/v1/citas/{cita_id}/desenlace` | **RF12.** Registrar `ATENDIDA` o `AUSENTE` (solo pasada la hora de inicio) | AC, RE, PR (solo sus citas) | 200 | 403, 404, 409 `TRANSICION_INVALIDA` |
| GET | `/api/v1/citas/{cita_id}` | Detalle de una cita | AC, RE, PR (solo sus citas) | 200 | 404 |
| GET | `/api/v1/agenda` | **RF20.** Agenda del día. Parámetros: `fecha`, `profesional_id` (opcional) | AC, RE, PR (solo la propia) | 200 | 403 |
| GET | `/api/v1/citas/conteo/por-estado` | **RF21.** Conteo por estado. Parámetros: `desde`, `hasta` | AC, RE | 200 | 422 `RANGO_INVALIDO` |

**Ejemplo — `POST /api/v1/citas`**

```json
{
  "paciente_id": 1,
  "profesional_id": 1,
  "servicio_id": 1,
  "inicio": "2026-12-01T09:00:00-06:00"
}
```

El campo `fin` **no** se envía: lo calcula el motor a partir de la duración del servicio (I4). La cita debe iniciar en el futuro.

**Ejemplo — `POST /api/v1/citas/{id}/cancelar`**

```json
{ "motivo": "El paciente solicitó posponer la consulta" }
```

**Ejemplo — `POST /api/v1/citas/{id}/desenlace`**

```json
{ "resultado": "ATENDIDA" }
```

**Ejemplo — `POST /api/v1/citas/{id}/reprogramar`**

```json
{ "inicio": "2026-12-02T10:00:00-06:00", "profesional_id": 2 }
```

`profesional_id` es opcional (por defecto se conserva el mismo profesional). La respuesta es la **nueva** cita, con `cita_origen_id` apuntando a la anterior, que queda en estado `REPROGRAMADA`.

#### Pacientes y ficha clínica (RF14–RF16)

| Método | Ruta | Descripción | Roles | Éxito | Errores específicos |
|---|---|---|---|---|---|
| POST | `/api/v1/pacientes` | **RF14.** Registrar paciente | AC, RE | 201 | 409 `DUPLICADO`, 422 |
| GET | `/api/v1/pacientes` | Búsqueda (`q`, `limit`, `offset`). **Sin** datos de contacto | AC, RE, PR | 200 | — |
| GET | `/api/v1/pacientes/{paciente_id}` | Detalle **con** contacto (**auditado**) | AC, RE, PR | 200 | 404 |
| PATCH | `/api/v1/pacientes/{paciente_id}` | **RF14.** Actualizar paciente (audita si cambia teléfono o correo) | AC, RE | 200 | 404, 422 |
| GET | `/api/v1/pacientes/{paciente_id}/citas` | **RF16.** Historial de citas con su estado | AC, RE, PR | 200 | 404 |
| POST | `/api/v1/citas/{cita_id}/nota` | **RF15.** Adjuntar nota a una cita atendida | PR (solo citas propias) | 201 | 403, 404, 409 `CITA_NO_ATENDIDA` |
| PUT | `/api/v1/citas/{cita_id}/nota` | **RF15.** Editar el contenido de la nota | PR (solo citas propias) | 200 | 403, 404 |
| GET | `/api/v1/citas/{cita_id}/nota` | **RF15.** Leer la nota (**auditado**) | PR (solo citas propias) | 200 | 403, 404 |

#### Auditoría (RF19)

| Método | Ruta | Descripción | Roles | Éxito |
|---|---|---|---|---|
| GET | `/api/v1/bitacora` | **RF19.** Bitácora con filtros `usuario_id`, `paciente_id`, `desde`, `hasta`, `limit` (1–500, def. 100), `offset` | AC | 200 |

La bitácora es *append-only*: no existen rutas de modificación ni de borrado, y el motor tampoco las permite.

---

## 12. Matriz de permisos

La matriz del enunciado es el **mínimo exigido**; esta implementación la respeta y la aplica en el servidor (`app/permisos.py`) y, además, en la base de datos mediante roles de mínimo privilegio.

| Operación | Adm. plataforma | Adm. clínica | Recepción | Profesional |
|---|:---:|:---:|:---:|:---:|
| Alta de clínicas (RF1) | ✅ | ❌ | ❌ | ❌ |
| Usuarios, servicios y profesionales (RF2–RF4) | ❌ | ✅ | ❌ | ❌ |
| Horarios y bloqueos (RF5, RF6) | ❌ | ✅ | ❌ | solo los propios |
| Consultar disponibilidad (RF7, RF8) | ❌ | ✅ | ✅ | ✅ |
| Reservar, reprogramar y cancelar (RF9–RF11) | ❌ | ✅ | ✅ | ❌ |
| Registrar desenlace (RF12) | ❌ | ✅ | ✅ | ✅ (solo sus citas) |
| Pacientes (RF14) | ❌ | ✅ | ✅ | solo lectura |
| Nota clínica (RF15) | ❌ | ❌ | ❌ | solo de citas propias |
| Historial del paciente (RF16) | ❌ | ✅ | ✅ (lectura) | ✅ |
| Bitácora de auditoría (RF19) | ❌ | ✅ | ❌ | ❌ |

Las operaciones de lectura de apoyo (catálogos, agenda del día, detalle de cita) se conceden a los roles clínicos y no amplían la matriz sobre datos protegidos. La restricción "solo los propios" se aplica en la capa de acceso (`exigir_profesional_propio`): ver [§11](../README.md#11-limitaciones-conocidas).
