# Modelo de datos

## 9. Modelo de datos

El esquema se define en [`database/migrations/V1__init.sql`](database/migrations/V1__init.sql). El diccionario de datos completo, atributo por atributo, está en [`docs/database/`](docs/database/).

### Diagrama entidad-relación

```mermaid
erDiagram
    clinica ||--o{ usuario : "pertenece (excepto ADMIN_PLATAFORMA)"
    clinica ||--o{ profesional : tiene
    clinica ||--o{ servicio : ofrece
    clinica ||--o{ paciente : atiende
    clinica ||--o{ cita : registra
    clinica ||--o{ bitacora_auditoria : audita

    rol ||--o{ usuario : define
    especialidad ||--o{ profesional : "especialidad de"
    especialidad ||--o{ servicio : "requerida por"
    estado_cita ||--o{ cita : "estado de"

    usuario ||--o| profesional : "inicia sesión como"
    profesional }o--o{ servicio : "profesional_servicio"
    profesional ||--o{ horario_atencion : "atiende en"
    profesional ||--o{ bloqueo_agenda : "se ausenta en"

    paciente ||--o{ cita : reserva
    profesional ||--o{ cita : atiende
    servicio ||--o{ cita : "define duración"
    cita ||--o| cita : "reprogramada desde"
    cita ||--o| nota_clinica : "se documenta en"
    usuario ||--o{ bitacora_auditoria : ejecuta
    paciente ||--o{ bitacora_auditoria : "es accedido"

    clinica {
        bigint clinica_id PK
        varchar nombre UK
        varchar zona_horaria
        boolean activa
    }
    usuario {
        bigint usuario_id PK
        bigint clinica_id FK "NULL solo para ADMIN_PLATAFORMA"
        smallint rol_id FK
        uuid keycloak_sub UK
        boolean activo
    }
    profesional {
        bigint profesional_id PK
        bigint clinica_id FK
        bigint usuario_id FK
        smallint especialidad_id FK
    }
    servicio {
        bigint servicio_id PK
        bigint clinica_id FK
        varchar nombre
        smallint duracion_min "1 a 480"
    }
    horario_atencion {
        bigint horario_id PK
        bigint profesional_id FK
        smallint dia_semana "1 lunes a 7 domingo"
        time hora_inicio
        time hora_fin
    }
    bloqueo_agenda {
        bigint bloqueo_id PK
        bigint profesional_id FK
        timestamptz inicio
        timestamptz fin
    }
    paciente {
        bigint paciente_id PK
        bigint clinica_id FK
        varchar identificacion "único por clínica"
        date fecha_nacimiento
    }
    cita {
        bigint cita_id PK
        bigint clinica_id FK
        bigint paciente_id FK
        bigint profesional_id FK
        bigint servicio_id FK
        timestamptz inicio
        timestamptz fin "inicio + duración (trigger)"
        smallint estado_id FK
        bigint cita_origen_id FK
    }
    nota_clinica {
        bigint nota_id PK
        bigint cita_id FK "UNIQUE: una nota por cita"
        bigint profesional_id FK
        text contenido
    }
    bitacora_auditoria {
        bigint bitacora_id PK
        bigint clinica_id FK
        bigint usuario_id FK
        bigint paciente_id FK
        varchar accion
        varchar entidad
        timestamptz ocurrido_en
    }
```

> `clinica_id` está presente en todas las tablas de negocio, y las claves foráneas son **compuestas** (incluyen `clinica_id`); el diagrama las simplifica por legibilidad.

### Catálogos globales

| Tabla | Contenido |
|---|---|
| `rol` | `1 ADMIN_PLATAFORMA`, `2 ADMIN_CLINICA`, `3 RECEPCION`, `4 PROFESIONAL` |
| `estado_cita` | `1 RESERVADA`, `2 ATENDIDA`, `3 AUSENTE`, `4 CANCELADA`, `5 REPROGRAMADA` |
| `especialidad` | Medicina General, Pediatría, Cardiología, Dermatología, Ginecología, Ortopedia |

### Máquina de estados de la cita

```mermaid
stateDiagram-v2
    [*] --> RESERVADA
    RESERVADA --> ATENDIDA: desenlace (solo pasada la hora de inicio)
    RESERVADA --> AUSENTE: desenlace (solo pasada la hora de inicio)
    RESERVADA --> CANCELADA: motivo y usuario obligatorios
    RESERVADA --> REPROGRAMADA: se crea una cita nueva enlazada
    ATENDIDA --> [*]
    AUSENTE --> [*]
    CANCELADA --> [*]
    REPROGRAMADA --> [*]
```

Solo `RESERVADA` es un estado vigente; los otros cuatro son finales y no admiten salida. La regla vive en el trigger `trg_cita_transicion_estado`, de modo que ninguna ruta puede saltársela.

### Normalización

El esquema está en **tercera forma normal**. Las desnormalizaciones deliberadas son dos:

1. **`cita.fin`** es derivable de `inicio` + `servicio.duracion_min`, pero se almacena porque las *exclusion constraints* (I1, I2) la necesitan, y porque así un cambio posterior en la duración del servicio no altera citas ya agendadas. Un trigger la mantiene consistente (I4).
2. **`clinica_id` en las tablas hijas** es redundante respecto a la cadena de claves foráneas, pero habilita las claves foráneas compuestas que impiden referencias entre clínicas.

### Datos semilla

`V2__seed.sql` carga, con **fechas relativas a `CURRENT_DATE`** para que la agenda siempre tenga citas futuras y pasadas:

- **Clínica Demo Norte:** administrador, recepcionista, tres profesionales (General, Pediatría, Cardiología), cuatro servicios (uno inactivo), horarios de 08:00 a 17:00 todos los días, cuatro pacientes, un bloqueo de agenda y citas en cada estado (reservada, atendida, ausente, cancelada y un par reprogramado), una nota clínica y registros de bitácora.
- **Clínica Demo Sur:** administrador, recepcionista, un profesional, un servicio, un paciente y una cita, pensada para comprobar el aislamiento entre clínicas.
