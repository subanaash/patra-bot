DROP INDEX IF EXISTS documents_ws_idx, chunks_ws_idx, conversations_recent, activity_recent, reports_ws_idx,
  generated_images_ws, uploaded_images_ws, datasets_ws_idx, records_ws_idx, agent_runs_ws_idx, departments_org_name;

-- 2. constraints created by 0003 (dependants first)
ALTER TABLE chunks      DROP CONSTRAINT IF EXISTS chunks_document_workspace_fk;
ALTER TABLE comparisons DROP CONSTRAINT IF EXISTS comparisons_doc_a_ws_fk;
ALTER TABLE comparisons DROP CONSTRAINT IF EXISTS comparisons_doc_b_ws_fk;
ALTER TABLE documents   DROP CONSTRAINT IF EXISTS documents_id_workspace_key;
ALTER TABLE agent_runs  DROP CONSTRAINT IF EXISTS agent_runs_org_fk;
ALTER TABLE agent_runs  DROP CONSTRAINT IF EXISTS agent_runs_workspace_fk;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons'] LOOP
    EXECUTE format('ALTER TABLE %I DROP CONSTRAINT IF EXISTS %I', t, t || '_workspace_fk');
  END LOOP;
  -- the uuid column goes back to its 0001 name; the columns become optional again
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons', 'agent_runs'] LOOP
    EXECUTE format('ALTER TABLE %I RENAME COLUMN workspace_id TO workspace_uid', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons'] LOOP
    EXECUTE format('ALTER TABLE %I ALTER COLUMN workspace_uid DROP NOT NULL, ALTER COLUMN organization_id DROP NOT NULL', t);
  END LOOP;
END $$;

-- 3. chats and activity: scope + text workspace id come back, primary key is (scope, id) again
ALTER TABLE conversations DROP CONSTRAINT conversations_pkey;
ALTER TABLE activity DROP CONSTRAINT activity_pkey;

ALTER TABLE conversations ADD COLUMN scope text, ADD COLUMN workspace_id text;
ALTER TABLE activity      ADD COLUMN scope text, ADD COLUMN workspace_id text;

UPDATE conversations x
   SET scope = COALESCE(w.legacy_scope, w.department_id::text, 'admin'),
       workspace_id = COALESCE(w.legacy_id, w.id::text)
  FROM workspaces w WHERE w.id = x.workspace_uid;
UPDATE activity x
   SET scope = COALESCE(w.legacy_scope, w.department_id::text, 'admin'),
       workspace_id = COALESCE(w.legacy_id, w.id::text)
  FROM workspaces w WHERE w.id = x.workspace_uid;

ALTER TABLE conversations ALTER COLUMN scope SET NOT NULL, ALTER COLUMN workspace_id SET NOT NULL;
ALTER TABLE activity      ALTER COLUMN scope SET NOT NULL, ALTER COLUMN workspace_id SET NOT NULL;
ALTER TABLE conversations ADD PRIMARY KEY (scope, id);
ALTER TABLE activity      ADD PRIMARY KEY (scope, id);

-- 4. the other tables get their text workspace_id back
ALTER TABLE documents        ADD COLUMN workspace_id text;
ALTER TABLE chunks           ADD COLUMN workspace_id text;
ALTER TABLE reports          ADD COLUMN workspace_id text;
ALTER TABLE generated_images ADD COLUMN workspace_id text;
ALTER TABLE uploaded_images  ADD COLUMN workspace_id text;

UPDATE documents        x SET workspace_id = COALESCE(w.legacy_id, w.id::text) FROM workspaces w WHERE w.id = x.workspace_uid;
UPDATE chunks           x SET workspace_id = COALESCE(w.legacy_id, w.id::text) FROM workspaces w WHERE w.id = x.workspace_uid;
UPDATE reports          x SET workspace_id = COALESCE(w.legacy_id, w.id::text) FROM workspaces w WHERE w.id = x.workspace_uid;
UPDATE generated_images x SET workspace_id = COALESCE(w.legacy_id, w.id::text) FROM workspaces w WHERE w.id = x.workspace_uid;
UPDATE uploaded_images  x SET workspace_id = COALESCE(w.legacy_id, w.id::text) FROM workspaces w WHERE w.id = x.workspace_uid;

ALTER TABLE documents       ALTER COLUMN workspace_id SET DEFAULT 'default', ALTER COLUMN workspace_id SET NOT NULL;
ALTER TABLE chunks          ALTER COLUMN workspace_id SET NOT NULL;
ALTER TABLE uploaded_images ALTER COLUMN workspace_id SET DEFAULT 'default', ALTER COLUMN workspace_id SET NOT NULL;

-- 5. departments: unique by name across the database again, organization optional again
ALTER TABLE departments ALTER COLUMN organization_id DROP NOT NULL;
ALTER TABLE departments ADD CONSTRAINT departments_name_key UNIQUE (name);

-- 6. the department-based indexes of 0000
CREATE INDEX documents_scope_idx ON documents (department_id, workspace_id);
CREATE INDEX chunks_scope_idx ON chunks (department_id, workspace_id);
CREATE INDEX conversations_recent ON conversations (scope, updated_at DESC);
CREATE INDEX activity_recent ON activity (scope, ts DESC);
CREATE INDEX generated_images_dept ON generated_images (department_id, created_at DESC);
CREATE INDEX uploaded_images_dept ON uploaded_images (department_id, created_at DESC);
CREATE INDEX datasets_scope_idx ON datasets (department_id);
CREATE INDEX records_scope_idx ON structured_records (department_id, record_type);

COMMENT ON TABLE organization IS NULL;
COMMENT ON TABLE workspaces_legacy IS NULL;