-- Stage 2a: the multi-tenant tables, plus new nullable columns on the old tables.
-- Nothing is removed or made strict here. 0002 fills the data in, 0003 makes it strict.

CREATE TABLE organizations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  slug text NOT NULL UNIQUE,
  description text NOT NULL DEFAULT '',
  rules text NOT NULL DEFAULT '',
  skills jsonb,                                   -- NULL = every skill allowed
  record_templates jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE departments ADD COLUMN organization_id uuid REFERENCES organizations(id) ON DELETE CASCADE;
ALTER TABLE departments ADD CONSTRAINT departments_id_org_key UNIQUE (id, organization_id);

-- Who belongs to which organization, and with which ORGANIZATION-level role.
-- owner / admin: manage people, departments and workspace membership. They do NOT read workspace data.
-- dept_admin: the same, limited to their own department.
CREATE TABLE organization_members (
  organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  org_role text NOT NULL DEFAULT 'member' CHECK (org_role IN ('owner', 'admin', 'dept_admin', 'member')),
  department_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (organization_id, user_id),
  UNIQUE (user_id),   -- one organization per account for now (email is globally unique)
  FOREIGN KEY (department_id, organization_id) REFERENCES departments(id, organization_id),
  CHECK (org_role <> 'dept_admin' OR department_id IS NOT NULL)
);
CREATE INDEX organization_members_dept ON organization_members (organization_id, department_id);

-- The old browser-made workspaces table is kept as a read-only archive.
ALTER TABLE workspaces RENAME TO workspaces_legacy;
ALTER TABLE workspaces_legacy RENAME CONSTRAINT workspaces_pkey TO workspaces_legacy_pkey;
ALTER TABLE workspaces_legacy RENAME CONSTRAINT workspaces_created_by_fkey TO workspaces_legacy_created_by_fkey;

CREATE TABLE workspaces (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  department_id uuid,
  name text NOT NULL,
  description text NOT NULL DEFAULT '',
  -- 'quarantined' = migrated from old data whose owner could not be decided safely.
  -- Nobody can open it until an admin resolves it (see migration_quarantine and the manage script).
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'quarantined')),
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  legacy_scope text,
  legacy_id text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, organization_id),
  UNIQUE (legacy_scope, legacy_id),
  FOREIGN KEY (department_id, organization_id) REFERENCES departments(id, organization_id),
  CHECK (status = 'quarantined' OR department_id IS NOT NULL)
);
CREATE INDEX workspaces_org_dept ON workspaces (organization_id, department_id);

CREATE TABLE workspace_members (
  workspace_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  user_id uuid NOT NULL,
  role text NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'viewer')),
  added_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, user_id),
  FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE,
  -- a person can only be added to a workspace of their own organization, and leaving the organization removes them
  FOREIGN KEY (organization_id, user_id) REFERENCES organization_members(organization_id, user_id) ON DELETE CASCADE
);
CREATE INDEX workspace_members_user ON workspace_members (user_id);

CREATE TABLE invitations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL,
  workspace_id uuid NOT NULL,
  invited_user_id uuid NOT NULL,
  role text NOT NULL CHECK (role IN ('admin', 'member', 'viewer')),
  invited_by uuid REFERENCES users(id) ON DELETE SET NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'declined', 'revoked')),
  expires_at timestamptz NOT NULL DEFAULT now() + interval '14 days',
  created_at timestamptz NOT NULL DEFAULT now(),
  responded_at timestamptz,
  FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE,
  FOREIGN KEY (organization_id, invited_user_id) REFERENCES organization_members(organization_id, user_id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX invitations_one_pending ON invitations (workspace_id, invited_user_id) WHERE status = 'pending';
CREATE INDEX invitations_user ON invitations (invited_user_id, status);

CREATE TABLE workspace_settings (
  workspace_id uuid PRIMARY KEY,
  organization_id uuid NOT NULL,
  instructions text NOT NULL DEFAULT '',          -- extra instructions given to the agent in this workspace only
  settings jsonb NOT NULL DEFAULT '{}',
  updated_by uuid REFERENCES users(id) ON DELETE SET NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE
);

CREATE TABLE workspace_agents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  name text NOT NULL,
  config jsonb NOT NULL DEFAULT '{}',
  enabled boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, name),
  FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE
);

-- Long-term agent memory. Every row belongs to exactly one workspace.
CREATE TABLE workspace_memory (
  id bigserial PRIMARY KEY,
  workspace_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  conversation_id text,
  kind text NOT NULL DEFAULT 'note',
  content text NOT NULL,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE
);
CREATE INDEX workspace_memory_ws ON workspace_memory (workspace_id, created_at DESC);

-- No foreign key on workspace_id: the log must survive deleting a workspace.
CREATE TABLE audit_logs (
  id bigserial PRIMARY KEY,
  organization_id uuid REFERENCES organizations(id) ON DELETE SET NULL,
  workspace_id uuid,
  actor_id uuid REFERENCES users(id) ON DELETE SET NULL,
  action text NOT NULL,
  target_type text,
  target_id text,
  detail jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_logs_org ON audit_logs (organization_id, created_at DESC);
CREATE INDEX audit_logs_ws ON audit_logs (workspace_id, created_at DESC);

-- Everything the migration could not assign safely lands here for an administrator to resolve.
CREATE TABLE migration_quarantine (
  id bigserial PRIMARY KEY,
  kind text NOT NULL,
  organization_id uuid,
  workspace_id uuid,
  legacy_scope text,
  legacy_id text,
  reason text NOT NULL,
  payload jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  resolved_by uuid REFERENCES users(id) ON DELETE SET NULL,
  resolution text
);

-- New columns on the old tables (filled by 0002, made strict by 0003).
ALTER TABLE documents          ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE chunks             ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE conversations      ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE activity           ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE reports            ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE generated_images   ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE uploaded_images    ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE datasets           ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE structured_records ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE comparisons        ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;
ALTER TABLE agent_runs         ADD COLUMN organization_id uuid, ADD COLUMN workspace_uid uuid;