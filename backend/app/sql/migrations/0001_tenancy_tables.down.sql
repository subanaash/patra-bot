-- Downgrade of 0001: removes the multi-tenant tables and the extra columns.
-- Run AFTER 0003 and 0002 have been downgraded (the runner does this in the right order).
--
-- SAFETY: this refuses to run if any of the tables it is about to drop still holds rows,
-- so organizations, workspaces, memberships, invitations or audit history are never lost silently.

DO $$
DECLARE t text;
DECLARE n bigint;
BEGIN
  FOREACH t IN ARRAY ARRAY['organizations', 'organization_members', 'workspaces', 'workspace_members',
                           'invitations', 'workspace_settings', 'workspace_agents', 'workspace_memory',
                           'audit_logs', 'migration_quarantine'] LOOP
    EXECUTE format('SELECT count(*) FROM %I', t) INTO n;
    IF n > 0 THEN
      RAISE EXCEPTION 'Cannot downgrade 0001: table % still has % row(s). Back them up and empty them first.', t, n;
    END IF;
  END LOOP;
END $$;

DROP TABLE invitations, workspace_settings, workspace_agents, workspace_memory, workspace_members,
           audit_logs, migration_quarantine;
DROP TABLE organization_members;
DROP TABLE workspaces;

-- Put the old browser-made workspaces table back under its original name and constraint names.
ALTER TABLE workspaces_legacy RENAME TO workspaces;
ALTER TABLE workspaces RENAME CONSTRAINT workspaces_legacy_pkey TO workspaces_pkey;
ALTER TABLE workspaces RENAME CONSTRAINT workspaces_legacy_created_by_fkey TO workspaces_created_by_fkey;

ALTER TABLE documents          DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE chunks             DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE conversations      DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE activity           DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE reports            DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE generated_images   DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE uploaded_images    DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE datasets           DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE structured_records DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE comparisons        DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;
ALTER TABLE agent_runs         DROP COLUMN IF EXISTS organization_id, DROP COLUMN IF EXISTS workspace_uid;

ALTER TABLE departments DROP CONSTRAINT IF EXISTS departments_id_org_key;
ALTER TABLE departments DROP COLUMN IF EXISTS organization_id;

DROP TABLE organizations;