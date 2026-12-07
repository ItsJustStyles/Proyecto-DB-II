-- Versión por cita, secuencia de cambios y cuenta de extracción

CREATE SEQUENCE cita_cambio_seq;

ALTER TABLE cita ADD COLUMN version integer NOT NULL DEFAULT 1;
-- El DEFAULT solo numera las filas existentes; luego lo asigna el trigger
ALTER TABLE cita ADD COLUMN cambio_seq bigint NOT NULL DEFAULT nextval('cita_cambio_seq');
ALTER TABLE cita ALTER COLUMN cambio_seq DROP DEFAULT;

CREATE INDEX ix_cita_cambio_seq ON cita (cambio_seq);

CREATE FUNCTION fn_cita_version() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.version := 1;
    ELSE
        NEW.version := OLD.version + 1;
    END IF;
    NEW.cambio_seq := nextval('cita_cambio_seq');
    RETURN NEW;
END $$;

CREATE TRIGGER trg_cita_version
    BEFORE INSERT OR UPDATE ON cita
    FOR EACH ROW EXECUTE FUNCTION fn_cita_version();

-- Pausa las escrituras (no las lecturas) hasta el fin de la transacción
CREATE FUNCTION fn_etl_bloquear_origen() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    LOCK TABLE cita, clinica, profesional, servicio IN SHARE MODE;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'medicitas_etl') THEN
        CREATE ROLE medicitas_etl LOGIN BYPASSRLS PASSWORD '${etl_password}';
    END IF;
END $$;

REVOKE ALL ON FUNCTION fn_etl_bloquear_origen() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fn_etl_bloquear_origen() TO medicitas_etl;

GRANT SELECT (cita_id, clinica_id, profesional_id, servicio_id, estado_id, cita_origen_id,
              inicio, fin, creada_en, actualizada_en, version, cambio_seq) ON cita TO medicitas_etl;
GRANT SELECT (clinica_id, nombre, zona_horaria, activa) ON clinica TO medicitas_etl;
GRANT SELECT (profesional_id, clinica_id, especialidad_id, nombre, activo) ON profesional TO medicitas_etl;
GRANT SELECT (servicio_id, clinica_id, especialidad_id, nombre, duracion_min, activo) ON servicio TO medicitas_etl;
GRANT SELECT ON especialidad, estado_cita TO medicitas_etl;