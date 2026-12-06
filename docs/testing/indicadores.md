# Prueba de los indicadores y conciliación en Superset (E2-9, CA6)

Ejecutar desde la raíz del proyecto, en PowerShell.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `analytics/sql/indicadores/a_…d_*.sql` | Las cuatro consultas Spark SQL. Superset utiliza estas mismas consultas. |
| `analytics/sql/indicadores/e_ultima_actualizacion.sql` | Fecha y lote de la última carga, para el dashboard. |
| `tests/analytics/indicadores/verificar_indicadores.py` | Crea un conjunto de control (`medicitas_control`) y compara contra lo esperado en Spark SQL. |
| `tests/analytics/indicadores/esperados.json` | Resultados calculados **a mano** (no salen de las consultas). |
| `tests/analytics/indicadores/conciliar_superset.py` | Consulta la API de Superset y concilia los 4 indicadores y `ultima_actualizacion` contra `medicitas_dw` sin caché obsoleta. |
| `tests/analytics/indicadores/consultar_dw.py` | Corre un indicador contra tu warehouse real. |
| `tests/analytics/test_indicadores.py` | Orquesta ambas partes en pytest: `verificar_indicadores.py` en `medicitas_etl_runner` con tope de `512m` + `conciliar_superset.py` contra el gateway. |

Las consultas no llevan nombre de base de datos: quien se conecta decide cuál usar
(`medicitas_dw` en producción, `medicitas_control` en la prueba).

## 1. Levantar y correr la prueba

```powershell
docker compose up -d
python -m pytest tests/analytics/test_indicadores.py -v
```

La prueba ejecuta dos fases consecutivas:
1. **Conciliación SQL aislada:** Crea la base `medicitas_control` (en `/datos/warehouse_control`) reutilizando `medicitas_etl_runner` con `SPARK_DRIVER_MEMORY=512m` (evitando levantar contenedores o JVMs extra), corre las consultas y borra la base temporal al terminar. No toca `medicitas_dw`.
2. **Conciliación visual y frescura en Superset:** Inicia sesión vía OIDC con el usuario administrador (`plataforma`), consulta los 5 gráficos del dashboard y verifica que coinciden con los valores reales de `medicitas_dw` (`is_cached` nulo) y reflejan la última carga completada.

## Resultado esperado

Veinte líneas `[PASA]` (`a1`–`e3` y `s1`–`s6`) que imprimen los verificadores; `pytest` resume el resultado al final.

| Prueba | Verifica |
|---|---|
| a1–a3 | Conteos por estado; ninguna cita se pierde ni se duplica por los JOIN; `REPROGRAMADA` aparte de `CANCELADA` |
| b1, c1, d1 | Ausentismo, cancelación y anticipación por clínica y periodo, incluidos denominadores nulos |
| b2, c2, d2 | Los mismos indicadores desglosados por profesional |
| b3, d3 | Denominador cero devuelve `NULL`, no `0` |
| c3 | La tasa de la clínica es `SUM/SUM` (`0.20`), no el promedio de las tasas por profesional (`0.25`) |
| e1 | Un periodo sin citas no devuelve filas |
| e2 | La última actualización corresponde al lote más reciente |
| e3 | Con una publicación en curso (`PUBLICANDO`) las consultas no devuelven resultados parciales |
| s1 | El dashboard y los 5 gráficos de indicadores existen y están accesibles en Superset |
| s2–s5 | Los 4 gráficos de indicadores en Superset concilian con los valores de `medicitas_dw` sin caché |
| s6 | El indicador de última actualización en Superset refleja la carga más reciente sin reutilizar resultados obsoletos |

## Conjunto de control (para verificar a mano)

| Clínica | Mes | Citas (estado, anticipación en horas) |
|---|---|---|
| 1 | 2026-11 | ATENDIDA 24, ATENDIDA 48, AUSENTE 72 (Dra. Mora); CANCELADA 10, REPROGRAMADA 5, RESERVADA 100 nacida de la reprogramada (Dr. Rojas) |
| 1 | 2026-12 | ATENDIDA 12, 36, 24 |
| 2 | 2026-11 | AUSENTE 20, AUSENTE 40, CANCELADA 8 |
| 3 | 2026-11 | RESERVADA 50, REPROGRAMADA 30 |
| 3 | 2026-12 | REPROGRAMADA 6 |

Ejemplo, clínica 1 / 2026-11: ausentismo `1/(2+1) = 0.333`; cancelación `1/(1+2+1+1) = 0.2` (la
reprogramada no cuenta); anticipación `(24+48+72+10+100)/5 = 50.8 h` (la reprogramada no cuenta).
Clínica 3 / 2026-12 solo tiene una reprogramada: los tres indicadores dan `NULL` ("sin datos").

## 2. Ver los indicadores en tu warehouse real

```powershell
docker exec medicitas_etl_runner mkdir -p /tmp/sql_dw
docker cp analytics\sql\. medicitas_etl_runner:/tmp/sql_dw/
Get-Content -Raw tests\analytics\indicadores\consultar_dw.py | docker exec -i `
  -e "HIVE_METASTORE_URI=thrift://hive-metastore:9083" `
  -e "SQL_DIR=/tmp/sql_dw" `
  -e "SPARK_DRIVER_MEMORY=512m" `
  medicitas_etl_runner python - c_tasa_cancelacion.sql
```

Cambie el nombre del archivo para ver los otros indicadores.

## Si falla

| Síntoma | Causa probable |
|---|---|
| `DIVIDE_BY_ZERO` | Una división sin `NULLIF`. Spark 4 trae ANSI activado y lanza error en vez de devolver `NULL`. |
| `c1`/`d1` fallan | Se contaron las reprogramadas en el denominador o en el promedio. |
| `a2` falla | Una dimensión tiene claves sustitutas repetidas y el JOIN duplica citas. |
| `s0. Superset o spark-thrift-server no estan arriba` | Falta levantar el stack completo con `docker compose up -d` antes de correr la conciliación visual. |
| `s2`–`s6` fallan por diferencia de valores o caché | Algún gráfico no usa `SUM(numerador) / NULLIF(SUM(denominador), 0)` o `NullCache` no está activo en `superset_config.py`. |

## Al armar el dashboard de Superset

Cada gráfico debe calcular `SUM(numerador) / NULLIF(SUM(denominador), 0)` sobre las columnas de
conteo, no promediar la columna de tasa. El caso `c3` muestra por qué.