DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
DROP FUNCTION IF EXISTS audit_logs_append_only();
DROP INDEX IF EXISTS audit_logs_outcome;
DROP INDEX IF EXISTS audit_logs_request;
DROP INDEX IF EXISTS audit_logs_actor;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS request_id;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS ip;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS outcome;
-- The role limits set by the up migration are harmless and are left in place.