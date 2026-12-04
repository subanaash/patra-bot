-- Stage 5: scheduled agents with Google email + calendar. Only ADDS tables.

-- 1. A user's connected Google account. The refresh token is stored ENCRYPTED (see app/core/crypto.py).
CREATE TABLE google_connections (
  user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  google_email text NOT NULL,
  refresh_token_enc text NOT NULL,
  scopes text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- 2. Scheduled tasks. Private to the person who created them.
--    anchor_at = the first run; next_run_at = the next run (NULL once nothing more will run).
CREATE TABLE scheduled_tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  workspace_id uuid REFERENCES workspaces(id) ON DELETE SET NULL,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title text NOT NULL,
  instruction text NOT NULL,
  recurrence text NOT NULL DEFAULT 'none' CHECK (recurrence IN ('none', 'daily', 'weekdays', 'weekly', 'monthly')),
  timezone text NOT NULL,
  anchor_at timestamptz NOT NULL,
  next_run_at timestamptz,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'completed', 'failed')),
  mode text NOT NULL DEFAULT 'auto' CHECK (mode IN ('auto', 'general')),
  document_ids text[] NOT NULL DEFAULT '{}',
  language text,
  -- Off by default. Only the owner can switch it on (through the API, never through the AI).
  auto_approve boolean NOT NULL DEFAULT false,
  allowed_recipients text[] NOT NULL DEFAULT '{}',
  locked_until timestamptz,
  last_run_at timestamptz,
  last_status text,
  consecutive_failures integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (status <> 'active' OR next_run_at IS NOT NULL)
);
CREATE INDEX scheduled_tasks_due ON scheduled_tasks (next_run_at) WHERE status = 'active';
CREATE INDEX scheduled_tasks_user ON scheduled_tasks (user_id, created_at DESC);

-- 3. History of every run of a task.
CREATE TABLE scheduled_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id uuid NOT NULL REFERENCES scheduled_tasks(id) ON DELETE CASCADE,
  trigger text NOT NULL DEFAULT 'schedule' CHECK (trigger IN ('schedule', 'manual')),
  status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'error')),
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  output text,
  error text,
  actions_created integer NOT NULL DEFAULT 0,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL
);
CREATE INDEX scheduled_runs_task ON scheduled_runs (task_id, started_at DESC);

-- 4. Emails and calendar events the AI PREPARED. Nothing is sent until the owner approves
--    (or the owner switched on auto-approve for that task and every recipient is on the allowed list).
CREATE TABLE agent_actions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  workspace_id uuid REFERENCES workspaces(id) ON DELETE SET NULL,
  task_id uuid REFERENCES scheduled_tasks(id) ON DELETE SET NULL,
  run_id uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  kind text NOT NULL CHECK (kind IN ('send_email', 'create_event')),
  payload jsonb NOT NULL,
  summary text NOT NULL,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'approved', 'executed', 'rejected', 'failed', 'expired')),
  auto_approved boolean NOT NULL DEFAULT false,
  result jsonb,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  decided_at timestamptz,
  executed_at timestamptz
);
CREATE INDEX agent_actions_user ON agent_actions (user_id, status, created_at DESC);