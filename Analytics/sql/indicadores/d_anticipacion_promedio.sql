SELECT f.clinica_id,
       COALESCE(c.nombre, CAST(f.clinica_id AS STRING))  AS clinica,
       f.anio_mes,
       COALESCE(p.nombre_profesional, '(sin profesional)') AS profesional,
       COALESCE(s.nombre_servicio,    '(sin servicio)')    AS servicio,
       SUM(CASE WHEN f.es_reprogramada = 0 THEN f.anticipacion_horas END)   AS horas_total,
       COUNT(CASE WHEN f.es_reprogramada = 0 THEN f.anticipacion_horas END) AS citas_consideradas,
       AVG(CASE WHEN f.es_reprogramada = 0 THEN f.anticipacion_horas END)   AS anticipacion_prom_horas
FROM fact_cita f
LEFT JOIN dim_clinica     c ON f.clinica_sk     = c.clinica_sk
LEFT JOIN dim_profesional p ON f.profesional_sk = p.profesional_sk
LEFT JOIN dim_servicio    s ON f.servicio_sk    = s.servicio_sk
WHERE (SELECT max(consultas_habilitadas) FROM etl_estado_publicacion) = 1
GROUP BY f.clinica_id, c.nombre, f.anio_mes, p.nombre_profesional, s.nombre_servicio