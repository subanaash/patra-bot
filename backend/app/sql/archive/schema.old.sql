CREATE TABLE IF NOT EXISTS reports (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid NOT NULL REFERENCES departments(id),
  title text NOT NULL,
  kind text NOT NULL DEFAULT 'summary',
  content text NOT NULL,
  data jsonb,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS organization (
  id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  name text NOT NULL DEFAULT '',
  description text NOT NULL DEFAULT '',
  rules text NOT NULL DEFAULT '',
  skills jsonb,
  record_templates jsonb NOT NULL DEFAULT '{}',
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true;
ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();

-- A report remembers the workspace it was written in, so every browser and every
-- teammate sees it in the same workspace.
ALTER TABLE IF EXISTS reports ADD COLUMN IF NOT EXISTS workspace_id text;

-- Workspaces, chats and dashboard activity are saved on the server, not in the browser.
-- "scope" is the department id (admins without a department share the scope 'admin').
-- Everyone in the same scope sees the same rows; other departments never do.
CREATE TABLE IF NOT EXISTS workspaces (
  scope text NOT NULL,
  id text NOT NULL,
  name text NOT NULL,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, id)
);

CREATE TABLE IF NOT EXISTS conversations (
  scope text NOT NULL,
  id text NOT NULL,
  workspace_id text NOT NULL,
  owner_id uuid REFERENCES users(id) ON DELETE SET NULL,
  title text NOT NULL DEFAULT 'New chat',
  pinned boolean NOT NULL DEFAULT false,
  document_ids jsonb NOT NULL DEFAULT '[]',
  messages jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, id)
);
CREATE INDEX IF NOT EXISTS conversations_recent ON conversations (scope, updated_at DESC);

CREATE TABLE IF NOT EXISTS activity (
  scope text NOT NULL,
  id text NOT NULL,
  ts bigint NOT NULL,
  type text NOT NULL,
  label text NOT NULL DEFAULT '',
  workspace_id text NOT NULL,
  user_id uuid REFERENCES users(id) ON DELETE SET NULL,
  PRIMARY KEY (scope, id)
);
CREATE INDEX IF NOT EXISTS activity_recent ON activity (scope, ts DESC);
ALTER TABLE IF EXISTS users ADD COLUMN IF NOT EXISTS language text;

CREATE TABLE IF NOT EXISTS generated_images (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  prompt text NOT NULL DEFAULT '',
  mime text NOT NULL,
  data bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS generated_images_dept ON generated_images (department_id, created_at DESC);

ALTER TABLE IF EXISTS generated_images ADD COLUMN IF NOT EXISTS workspace_id text;

CREATE TABLE IF NOT EXISTS uploaded_images (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid,
  workspace_id text NOT NULL DEFAULT 'default',
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  document_id uuid,
  filename text NOT NULL DEFAULT '',
  mime text NOT NULL,
  data bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS uploaded_images_dept ON uploaded_images (department_id, created_at DESC);