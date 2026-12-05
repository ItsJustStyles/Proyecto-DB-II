# Prueba de los indicadores (E2-9, CA6)

Ejecutar desde la raíz del proyecto, en PowerShell.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `Analytics/sql/indicadores/a_…d_*.sql` | Las cuatro consultas Spark SQL. Superset usará estas mismas. |
| `Analytics/sql/indicadores/e_ultima_actualizacion.sql` | Fecha de la última carga, para el dashboard. |
| `Tests/indicadores/test_indicadores.py` | Crea un conjunto de control y compara contra lo esperado. |
| `Tests/indicadores/esperados.json` | Resultados calculados **a mano** (no salen de las consultas). |
| `Tests/indicadores/consultar_dw.py` | Corre un indicador contra tu warehouse real. |
| `Tests/test_indicadores.ps1` | Lanza la prueba dentro de `etl-worker`. |

Las consultas no llevan nombre de base de datos: quien se conecta decide cuál usar
(`medicitas_dw` en producción, `medicitas_control` en la prueba).

## 1. Levantar y correr la prueba

```powershell
docker compose up -d --build
powershell -ExecutionPolicy Bypass -File Tests\test_indicadores.ps1
```

La prueba crea la base `medicitas_control` (en `/datos/warehouse_control`), corre las consultas
y la borra al terminar. No toca `medicitas_dw`.

## Resultado esperado

Catorce líneas `[PASA]` y al final `Todo paso.`

| Prueba | Verifica |
|---|---|
| a1–a3 | Conteos por estado; ninguna cita se pierde ni se duplica por los JOIN; REPROGRAMADA aparte de CANCELADA |
| b1, c1, d1 | Ausentismo, cancelación y anticipación por clínica y periodo, incluidos denominadores nulos |
| b2, c2, d2 | Los mismos indicadores desglosados por profesional |
| b3, d3 | Denominador cero devuelve NULL, no 0 |
| c3 | La tasa de la clínica es SUM/SUM (0.20), no el promedio de las tasas por profesional (0.25) |
| e1 | Un periodo sin citas no devuelve filas |
| e2 | La última actualización corresponde al lote más reciente |

## Conjunto de control (para verificar a mano)

| Clínica | Mes | Citas (estado, anticipación en horas) |
|---|---|---|
| 1 | 2026-11 | ATENDIDA 24, ATENDIDA 48, AUSENTE 72 (Dra. Mora); CANCELADA 10, REPROGRAMADA 5, RESERVADA 100 nacida de la reprogramada (Dr. Rojas) |
| 1 | 2026-12 | ATENDIDA 12, 36, 24 |
| 2 | 2026-11 | AUSENTE 20, AUSENTE 40, CANCELADA 8 |
| 3 | 2026-11 | RESERVADA 50, REPROGRAMADA 30 |
| 3 | 2026-12 | REPROGRAMADA 6 |

Ejemplo, clínica 1 / 2026-11: ausentismo 1/(2+1) = 0.333; cancelación 1/(1+2+1+1) = 0.2 (la
reprogramada no cuenta); anticipación (24+48+72+10+100)/5 = 50.8 h (la reprogramada no cuenta).
Clínica 3 / 2026-12 solo tiene una reprogramada: los tres indicadores dan NULL ("sin datos").

## 2. Ver los indicadores en tu warehouse real

```powershell
$RAIZ = (Get-Location).Path
Get-Content -Raw Tests\indicadores\consultar_dw.py | docker compose run --rm -T --no-deps `
  -v "${RAIZ}\Analytics\sql:/sql:ro" --entrypoint python `
  -e "HIVE_METASTORE_URI=thrift://hive-metastore:9083" etl-worker - c_tasa_cancelacion.sql
```

Cambie el nombre del archivo para ver los otros indicadores.

## Si falla

| Síntoma | Causa probable |
|---|---|
| `DIVIDE_BY_ZERO` | Una división sin `NULLIF`. Spark 4 trae ANSI activado y lanza error en vez de devolver NULL. |
| `c1`/`d1` fallan | Se contaron las reprogramadas en el denominador o en el promedio. |
| `a2` falla | Una dimensión tiene claves sustitutas repetidas y el JOIN duplica citas. |
| No encuentra `/sql` | Falta el `-v` o la ruta de Windows con espacios (use comillas). |

## Al armar el dashboard de Superset

Cada gráfico debe calcular `SUM(numerador) / NULLIF(SUM(denominador), 0)` sobre las columnas de
conteo, no promediar la columna de tasa. El caso `c3` muestra por qué.