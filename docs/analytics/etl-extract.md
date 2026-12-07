# Extracción del OLTP

`analytics/etl/extract.py` es la primera etapa del ETL. Lee del OLTP las citas que cambiaron desde el último punto de control, junto con las dimensiones completas, y deja un lote crudo en `/datos/crudos`. No transforma ni publica nada: su salida es la entrada de `transform.py`.

## Entrada y salida

| Elemento | Detalle |
|---|---|
| Origen | PostgreSQL (contenedor `db`), conexión JDBC de PySpark y conexión `psycopg2` de control |
| Rol de base de datos | `medicitas_etl` (`LOGIN`, `BYPASSRLS`, solo `SELECT` por columna sobre `cita` y dimensiones) |
| Destino | `/datos/crudos/lote_<AAAAMMDDTHHMMSSffffffZ>/` dentro del volumen `etl_datos` |
| Manifiesto | `/datos/crudos/lote_*/manifiesto.json` con `estado: COMPLETO`, ventana y cantidades |
| Punto de control | `/datos/checkpoint/extraccion.json` (`cambio_seq`, `lote_id`) |
| Checkpoint inicial | `cambio_seq = 0` si el archivo no existe |

## Cómo se garantiza una extracción incremental consistente

1. **Bloqueo de concurrencia.** Toma `pg_try_advisory_lock(2026001)`; si otra extracción está en curso, falla de inmediato. La conexión de control se cierra en `finally`.
2. **Pausa de escrituras.** Ejecuta `fn_etl_bloquear_origen()`, que hace `LOCK TABLE cita, clinica, profesional, servicio IN SHARE MODE` y espera como máximo `lock_timeout = 30s`. Las escrituras al OLTP quedan en pausa; las lecturas siguen disponibles. El bloqueo se libera al hacer `commit`, después de leer las citas y las dimensiones.
3. **Ventana monótona.** La consulta filtra `cambio_seq > <desde>` (exclusivo). `cambio_seq` lo asigna un trigger en cada `INSERT`/`UPDATE` de `cita`; nunca retrocede.
4. **Conteo de control.** Antes de leer con JDBC, cuenta las filas esperadas con la misma condición. Si las filas leídas no coinciden, aborta el lote.
5. **Escritura atómica.** Escribe en `<lote>.tmp`; solo si todo termina bien renombra a `lote_*`. El checkpoint se guarda después del renombrado y con `os.replace` sobre un `.tmp`, de modo que un fallo deja el lote incompleto visible o el checkpoint sin avanzar, nunca ambos a medias.
6. **Lectura por periodo (opcional).** `--fecha-inicio`/`--fecha-fin` (ISO 8601) agregan condiciones sobre `inicio` y fuerzan `desde = 0`; en ese caso **no** se avanza el checkpoint, porque es una lectura selectiva, no la ventana incremental.

## Columnas de `cita` que se extraen

`ESQUEMA_CITA` fija el esquema explícito. No se usa `SELECT *`.

| Columna | Tipo | Uso en la Etapa 2 |
|---|---|---|
| `cita_id`, `clinica_id` | `bigint` | Clave de negocio y tenant |
| `profesional_id`, `servicio_id` | `bigint` | Referencias a dimensiones |
| `estado_id` | `int` | Indicadores y banderas |
| `cita_origen_id` | `bigint` | Enlace de reprogramación (se conserva en `fact_cita`) |
| `inicio`, `fin`, `creada_en`, `actualizada_en` | `timestamptz` | Hechos, partición mensual y anticipación |
| `version`, `cambio_seq` | `int`, `bigint` | Deduplicación y control incremental |

Las dimensiones se extraen completas en cada lote: `clinica`, `profesional`, `servicio`, `especialidad` y `estado_cita`. Son pequeñas y se usan para resolver claves sustitutas y validar referencias.

## Qué no se extrae

Ni `paciente`, ni `nota_clinica`, ni datos de contacto, ni `motivo_cancelacion`. El rol `medicitas_etl` no tiene privilegios sobre esas columnas/tablas. Es una decisión de privacidad, no una omisión: ver [`seguridad.md`](seguridad.md).

## Manifiesto del lote

```json
{
  "estado": "COMPLETO",
  "lote_id": "lote_20261205T120000000000Z",
  "ventana": {"desde_exclusivo": 0, "hasta_inclusivo": 42, "fecha_inicio": null, "fecha_fin": null},
  "cantidades": {"cita": 15, "clinica": 2, "profesional": 4, "servicio": 5, "especialidad": 6, "estado_cita": 5},
  "esquemas": {"cita": "...", "clinica": "..."}
}
```

## Uso

```powershell
# Desde el contenedor de trabajo
docker compose exec etl-worker python extract.py

# Reprocesar un lote o un periodo
docker compose exec etl-worker python extract.py --lote-id lote_20261205T120000000000Z
docker compose exec etl-worker python extract.py --fecha-inicio 2026-11-01 --fecha-fin 2026-11-30
```

La salida normal termina con `OK <lote>: <n> citas, checkpoint <desde> -> <hasta>`.

## Pruebas

| Prueba | Qué verifica |
|---|---|
| `tests/analytics/test_extract.py` | Extracción inicial, lote sin cambios (0 citas), un cambio (1 cita), fallo simulado (`FALLAR_ANTES_DE_PUBLICAR=1`) sin avanzar checkpoint, y reintento que recupera y limpia el `.tmp` |

La prueba modifica la versión de una cita en la base de desarrollo; no debe correr en paralelo con otras operaciones sobre la pila. Detalle en [`docs/testing/etl.md`](../testing/etl.md).

> Limitación conocida: si el proceso muere justo después de `commit` del bloqueo y antes de escribir el manifiesto, el lote queda en `.tmp` y el checkpoint no avanza; la siguiente ejecución lo limpia y vuelve a extraer esa ventana. No hay pérdida ni duplicación, pero sí trabajo repetido.
