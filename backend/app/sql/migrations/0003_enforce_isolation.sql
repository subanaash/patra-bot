-- Stage 2c: make isolation a rule of the database itself, not only of the application.
-- After this file, a row cannot exist without a workspace and organization, and a row's organization
-- can never differ from its workspace's organization.

-- Departments are unique per organization, not globally.
ALTER TABLE departments DROP CONSTRAINT IF EXISTS departments_name_key;
ALTER TABLE departments ALTER COLUMN organization_id SET NOT NULL;
CREATE UNIQUE INDEX departments_org_name ON departments (organization_id, lower(name));

-- Replace the old text workspace_id (made up by the browser) with the real workspace uuid.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports',
                           'generated_images', 'uploaded_images'] LOOP
    EXECUTE format('ALTER TABLE %I DROP COLUMN workspace_id', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons', 'agent_runs'] LOOP
    EXECUTE format('ALTER TABLE %I RENAME COLUMN workspace_uid TO workspace_id', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons'] LOOP
    EXECUTE format('ALTER TABLE %I ALTER COLUMN workspace_id SET NOT NULL, ALTER COLUMN organization_id SET NOT NULL', t);
    -- organization must match the workspace's organization, and deleting a workspace deletes its data
    EXECUTE format(
      'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (workspace_id, organization_id) REFERENCES workspaces(id, organization_id) ON DELETE CASCADE',
      t, t || '_workspace_fk');
  END LOOP;
END $$;

-- agent_runs keep their log even if a workspace is deleted.
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_org_fk FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE SET NULL;
ALTER TABLE agent_runs ADD CONSTRAINT agent_runs_workspace_fk FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE SET NULL;

-- A chunk must live in the same workspace as its document (the database refuses anything else).
ALTER TABLE documents ADD CONSTRAINT documents_id_workspace_key UNIQUE (id, workspace_id);
ALTER TABLE chunks ADD CONSTRAINT chunks_document_workspace_fk
  FOREIGN KEY (document_id, workspace_id) REFERENCES documents(id, workspace_id) ON DELETE CASCADE;
-- Same for a comparison: both documents must be in the comparison's workspace.
ALTER TABLE comparisons ADD CONSTRAINT comparisons_doc_a_ws_fk
  FOREIGN KEY (document_a, workspace_id) REFERENCES documents(id, workspace_id) ON DELETE CASCADE;
ALTER TABLE comparisons ADD CONSTRAINT comparisons_doc_b_ws_fk
  FOREIGN KEY (document_b, workspace_id) REFERENCES documents(id, workspace_id) ON DELETE CASCADE;

-- Chats and activity are unique inside a workspace (ids are still made by the browser, so never globally).
ALTER TABLE conversations DROP CONSTRAINT conversations_pkey;
ALTER TABLE conversations DROP COLUMN scope;
ALTER TABLE conversations ADD PRIMARY KEY (workspace_id, id);
ALTER TABLE activity DROP CONSTRAINT activity_pkey;
ALTER TABLE activity DROP COLUMN scope;
ALTER TABLE activity ADD PRIMARY KEY (workspace_id, id);

-- Indexes: the old department-based ones are replaced by workspace-based ones.
DROP INDEX IF EXISTS documents_scope_idx, chunks_scope_idx, conversations_recent, activity_recent,
  generated_images_dept, uploaded_images_dept, datasets_scope_idx, records_scope_idx;
CREATE INDEX documents_ws_idx ON documents (workspace_id, created_at DESC);
CREATE INDEX chunks_ws_idx ON chunks (workspace_id, document_id);
CREATE INDEX conversations_recent ON conversations (workspace_id, updated_at DESC);
CREATE INDEX activity_recent ON activity (workspace_id, ts DESC);
CREATE INDEX reports_ws_idx ON reports (workspace_id, created_at DESC);
CREATE INDEX generated_images_ws ON generated_images (workspace_id, created_at DESC);
CREATE INDEX uploaded_images_ws ON uploaded_images (workspace_id, created_at DESC);
CREATE INDEX datasets_ws_idx ON datasets (workspace_id);
CREATE INDEX records_ws_idx ON structured_records (workspace_id, record_type);
CREATE INDEX agent_runs_ws_idx ON agent_runs (workspace_id, started_at DESC);

COMMENT ON TABLE organization IS 'Deprecated: replaced by organizations. Kept only so old data is not lost.';
COMMENT ON TABLE workspaces_legacy IS 'Read-only archive of the old department-scoped workspaces. Safe to drop after the quarantine is resolved.';