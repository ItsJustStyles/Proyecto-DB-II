# Carga y publicación

`analytics/etl/load.py` publica en `/datos/warehouse` los lotes que `transform.py` dejó en `LISTO_PARA_PUBLICAR`, de forma que el warehouse nunca quede a medio escribir y que ninguna consulta vea resultados parciales. También registra las tablas externas en Hive Metastore.

## Pasos

1. **Verificar o recuperar el bloqueo.** Si la ejecución anterior murió mientras publicaba (`PUBLICANDO` o `FALLIDO_BLOQUEADO`), restaura el respaldo y deja el warehouse disponible; si no hay respaldo automático, mantiene las consultas bloqueadas y falla.
2. **Catalogar el warehouse.** Crea `medicitas_dw`, las tablas externas Parquet y repara las particiones (`MSCK REPAIR TABLE`). Esto permite que Superset consulte aunque todavía no haya datos.
3. **Detectar lotes listos.** Lee `/datos/checkpoint/carga.json` y procesa en orden los `lote_*` con manifiesto `LISTO_PARA_PUBLICAR` posteriores al último cargado. `--lote-id` fuerza uno concreto.
4. **Respaldar.** Copia las cuatro dimensiones, `etl_control_cargas` y las particiones `fact_cita` que se van a tocar a `/datos/warehouse/.backup_<lote>/`.
5. **Cerrar el gate.** Escribe `estado_publicacion.json` con `PUBLICANDO`, `consultas_habilitadas: false` y la lista de particiones pendientes; además sobreescribe `etl_estado_publicacion/estado.parquet` con una escritura atómica. Los indicadores filtran por ese gate.
6. **Publicar dimensiones.** Reemplaza completas `dim_clinica`, `dim_profesional`, `dim_servicio` y `dim_fecha` (reconstrucción con claves estables).
7. **Publicar particiones.** Reemplaza solo las `fact_cita/anio_mes=AAAA-MM` afectadas; tras cada una actualiza el manifiesto de estado con las completadas y pendientes.
8. **Registrar la carga.** Añade una fila a `etl_control_cargas` con `lote_id`, `actualizado_en_utc`, `citas_leidas`, `citas_validas`, `citas_cuarentena` y `particiones_actualizadas`.
9. **Reabrir el gate, borrar respaldo y avanzar checkpoint.** El checkpoint de carga se escribe al final, con `os.replace` sobre un `.tmp`. Si algo falla, la excepción deja el estado `FALLIDO_BLOQUEADO` y el gate cerrado.

## Estados del gate

`/datos/checkpoint/estado_publicacion.json` y la tabla `etl_estado_publicacion` comparten el estado. Los indicadores solo devuelven filas cuando `consultas_habilitadas = 1`.

| Estado | Significado | ¿Consultas? |
|---|---|---|
| `DISPONIBLE` | Publicación completa e íntegra | Sí |
| `PUBLICANDO` | Sustitución física en curso | No |
| `FALLIDO_BLOQUEADO` | Falló la publicación; queda respaldo para recuperar | No |
| `RECUPERADO_Y_DISPONIBLE` | Se restauró el respaldo y se reabrió el gate | Sí (se normaliza a `DISPONIBLE`) |

## Recuperación

Si el proceso muere entre el respaldo y el cierre del gate, el warehouse queda **bloqueado**, no corrupto. La siguiente ejecución de `load.py` detecta el estado, restaura las dimensiones y las particiones pendientes desde `.backup_<lote>/`, borra el respaldo y reabre el gate.

La recuperación es **manual en el sentido operativo**: nadie la dispara sola. Hay que volver a ejecutar la carga (Airflow la reintenta dos veces con 30 s de espera). Si el respaldo ya no existe y el estado quedó en `FALLIDO_BLOQUEADO`, `load.py` falla con un mensaje explícito y las consultas siguen deshabilitadas hasta reconstruir el warehouse. No hay *watchdog* externo.

## Garantías

| Garantía | Mecanismo |
|---|---|
| Una versión antigua no revierte una nueva | La reconstrucción por partición deduplica por `(clinica_id, cita_id)` y se queda con `version` y `cambio_seq` más altos |
| No se publican particiones no afectadas | Solo se copian las `anio_mes` del manifiesto |
| No hay lectura de un warehouse a medio escribir | Gate de consultas en los cuatro indicadores y la marca de última carga |
| Una publicación fallida es reversible | Respaldo previo por lote |
| Reintentos idempotentes | Reemplazo completo de dimensiones y de las particiones afectadas; la misma entrada produce el mismo resultado |
| Escrituras de estado atómicas | `.tmp` + `os.replace` / `os.rename` |

## Uso

```powershell
docker compose exec etl-worker python load.py
docker compose exec etl-worker python load.py --lote-id lote_20261205T120000000000Z
```

## Pruebas

| Prueba | Qué verifica |
|---|---|
| `tests/analytics/test_pipeline.py` | Publicación completa y conciliación warehouse ↔ Superset |
| `tests/analytics/test_ca1_instalacion.py` | Persistencia del catálogo y del warehouse tras reiniciar servicios |
| `tests/analytics/test_indicadores.py` | El gate bloquea/desbloquea las consultas y los indicadores se calculan sobre un conjunto de control |

La prueba de fallo simulado (`FALLAR_EN_PUBLICACION=1`) levanta `FALLIDO_BLOQUEADO` y comprueba que el gate impide leer resultados parciales; la ejecución siguiente recupera el respaldo. Está descrita en [`docs/testing/indicadores.md`](../testing/indicadores.md).
