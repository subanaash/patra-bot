-- Baseline: the schema Patra Bot had before multi-tenancy, taken from a pg_dump of the working database.
-- Every statement is IF NOT EXISTS, so on an existing database this file changes nothing, and on a
-- brand-new database it builds the same starting point.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS departments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL UNIQUE,
  name text NOT NULL,
  role text NOT NULL,
  department_id uuid REFERENCES departments(id),
  api_key_hash text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now(),
  active boolean NOT NULL DEFAULT true,
  language text,
  CONSTRAINT users_role_check CHECK (role = ANY (ARRAY['admin','manager','member','viewer']))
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

CREATE TABLE IF NOT EXISTS workspaces (
  scope text NOT NULL,
  id text NOT NULL,
  name text NOT NULL,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, id)
);

CREATE TABLE IF NOT EXISTS documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid NOT NULL REFERENCES departments(id),
  workspace_id text NOT NULL DEFAULT 'default',
  owner_id uuid REFERENCES users(id) ON DELETE SET NULL,
  filename text NOT NULL,
  file_type text NOT NULL,
  size_bytes bigint NOT NULL DEFAULT 0,
  status text NOT NULL,
  full_text text NOT NULL DEFAULT '',
  chunk_count integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_scope_idx ON documents (department_id, workspace_id);

CREATE TABLE IF NOT EXISTS chunks (
  id bigserial PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  department_id uuid NOT NULL REFERENCES departments(id),
  workspace_id text NOT NULL,
  page integer,
  content text NOT NULL,
  embedding vector(768) NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_scope_idx ON chunks (department_id, workspace_id);

CREATE TABLE IF NOT EXISTS agent_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid REFERENCES departments(id),
  user_id uuid REFERENCES users(id) ON DELETE SET NULL,
  conversation_id text,
  question text NOT NULL,
  intent text,
  answer text,
  status text NOT NULL DEFAULT 'running',
  error text,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS agent_runs_scope_idx ON agent_runs (department_id, started_at DESC);

CREATE TABLE IF NOT EXISTS tool_calls (
  id bigserial PRIMARY KEY,
  run_id uuid NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
  tool_name text NOT NULL,
  input jsonb NOT NULL DEFAULT '{}',
  output_summary text,
  status text NOT NULL,
  duration_ms integer,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS comparisons (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid NOT NULL REFERENCES departments(id),
  document_a uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  document_b uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  summary text NOT NULL DEFAULT '',
  differences jsonb NOT NULL DEFAULT '[]',
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now()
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

CREATE TABLE IF NOT EXISTS datasets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid NOT NULL REFERENCES departments(id),
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  schema_name text NOT NULL,
  table_name text NOT NULL,
  title text NOT NULL,
  columns jsonb NOT NULL,
  row_count integer NOT NULL,
  sample jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS datasets_scope_idx ON datasets (department_id);

CREATE TABLE IF NOT EXISTS structured_records (
  id bigserial PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  department_id uuid NOT NULL REFERENCES departments(id),
  record_type text NOT NULL,
  data jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS records_scope_idx ON structured_records (department_id, record_type);

CREATE TABLE IF NOT EXISTS reports (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid NOT NULL REFERENCES departments(id),
  title text NOT NULL,
  kind text NOT NULL DEFAULT 'summary',
  content text NOT NULL,
  data jsonb,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  workspace_id text
);

CREATE TABLE IF NOT EXISTS generated_images (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  department_id uuid,
  created_by uuid REFERENCES users(id) ON DELETE SET NULL,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  prompt text NOT NULL DEFAULT '',
  mime text NOT NULL,
  data bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  workspace_id text
);
CREATE INDEX IF NOT EXISTS generated_images_dept ON generated_images (department_id, created_at DESC);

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