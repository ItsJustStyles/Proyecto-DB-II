SELECT MAX(actualizado_en_utc) AS actualizado_en_utc,
       MAX_BY(lote_id, actualizado_en_utc) AS ultimo_lote
FROM etl_control_cargas