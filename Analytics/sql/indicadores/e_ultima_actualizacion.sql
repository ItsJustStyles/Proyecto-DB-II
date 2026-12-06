SELECT c.clinica_id,
       MAX(e.actualizado_en_utc) AS actualizado_en_utc,
       MAX_BY(e.lote_id, e.actualizado_en_utc) AS ultimo_lote
FROM dim_clinica c
LEFT JOIN etl_control_cargas e ON 1 = 1
WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1
GROUP BY c.clinica_id