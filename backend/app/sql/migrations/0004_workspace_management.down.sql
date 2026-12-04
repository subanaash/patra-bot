
DROP INDEX IF EXISTS audit_logs_action;
DROP INDEX IF EXISTS invitations_workspace;
ALTER TABLE invitations DROP COLUMN IF EXISTS responded_by;

UPDATE invitations SET status = 'revoked' WHERE status = 'expired';
ALTER TABLE invitations DROP CONSTRAINT IF EXISTS invitations_status_check;
ALTER TABLE invitations ADD CONSTRAINT invitations_status_check
  CHECK (status IN ('pending', 'accepted', 'declined', 'revoked'));

DROP INDEX IF EXISTS workspace_members_one_owner;
ALTER TABLE workspaces DROP COLUMN IF EXISTS visibility;