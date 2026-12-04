
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS outcome text NOT NULL DEFAULT 'success';
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS ip text;
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS request_id text;

CREATE INDEX IF NOT EXISTS audit_logs_actor ON audit_logs (actor_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_logs_request ON audit_logs (request_id) WHERE request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS audit_logs_outcome ON audit_logs (organization_id, created_at DESC) WHERE outcome <> 'success';

CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF current_setting('patra.allow_audit_purge', true) = 'on' THEN
      RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only (delete refused)';
  END IF;

  -- UPDATE: only "set the organization / actor to NULL" (the foreign keys' ON DELETE SET NULL) is allowed.
  IF NEW.id = OLD.id
     AND NEW.workspace_id IS NOT DISTINCT FROM OLD.workspace_id
     AND NEW.action = OLD.action
     AND NEW.target_type IS NOT DISTINCT FROM OLD.target_type
     AND NEW.target_id IS NOT DISTINCT FROM OLD.target_id
     AND NEW.detail = OLD.detail
     AND NEW.created_at = OLD.created_at
     AND NEW.outcome = OLD.outcome
     AND NEW.ip IS NOT DISTINCT FROM OLD.ip
     AND NEW.request_id IS NOT DISTINCT FROM OLD.request_id
     AND (NEW.organization_id IS NULL OR NEW.organization_id IS NOT DISTINCT FROM OLD.organization_id)
     AND (NEW.actor_id IS NULL OR NEW.actor_id IS NOT DISTINCT FROM OLD.actor_id) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'audit_logs is append-only (update refused)';
END;
$fn$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
CREATE TRIGGER audit_logs_append_only
  BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();

-- Department reader roles (rd_<uuid>): connection cap, read-only by default, statement timeout.
DO $do$
DECLARE r record;
BEGIN
  FOR r IN SELECT rolname FROM pg_roles WHERE rolname LIKE 'rd\_%' LOOP
    EXECUTE format('ALTER ROLE %I CONNECTION LIMIT 5', r.rolname);
    EXECUTE format('ALTER ROLE %I SET default_transaction_read_only = on', r.rolname);
    EXECUTE format('ALTER ROLE %I SET statement_timeout = %L', r.rolname, '5000ms');
  END LOOP;
END
$do$;