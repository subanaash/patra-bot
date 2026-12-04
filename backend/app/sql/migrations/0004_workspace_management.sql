-- Stage 4: workspace ownership, sharing and invitations. Only ADDS to what 0001-0003 created.

-- 1. Private by default. A workspace becomes 'shared' only when an owner/workspace admin says so.
ALTER TABLE workspaces
  ADD COLUMN visibility text NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared'));

-- Safety for any existing data: a workspace that already has more than one member is shared.
UPDATE workspaces w SET visibility = 'shared'
WHERE (SELECT count(*) FROM workspace_members m WHERE m.workspace_id = w.id) > 1;

-- 2. Exactly one owner per workspace, enforced by the database. (Ownership transfer therefore
--    demotes the old owner first and promotes the new one second, inside one transaction.)
CREATE UNIQUE INDEX workspace_members_one_owner ON workspace_members (workspace_id) WHERE role = 'owner';

-- 3. Invitations can expire (the status is written the first time somebody touches an expired one).
ALTER TABLE invitations DROP CONSTRAINT IF EXISTS invitations_status_check;
ALTER TABLE invitations ADD CONSTRAINT invitations_status_check
  CHECK (status IN ('pending', 'accepted', 'declined', 'revoked', 'expired'));

-- 4. Who answered an invitation (always the invited person; recorded for the audit trail).
ALTER TABLE invitations ADD COLUMN responded_by uuid REFERENCES users(id) ON DELETE SET NULL;

-- 5. Look-ups used by the new API.
CREATE INDEX invitations_workspace ON invitations (workspace_id, status);
CREATE INDEX audit_logs_action ON audit_logs (organization_id, action, created_at DESC);