-- Stage 2b: move the existing data into the new model WITHOUT guessing.
--
-- Rules:
--  * Everything that existed so far belongs to ONE organization (the old app had only one).
--  * Each old (department, workspace id) pair becomes one real, private workspace.
--  * Its owner is the person recorded as its creator, but only if that person is still in the same department.
--  * If the owner cannot be decided safely, the workspace is created as 'quarantined': nobody can open it
--    and it is listed in migration_quarantine for an administrator to resolve.
--  * Other people in the department do NOT get access. They must be invited.

DO $$
DECLARE
  default_org uuid;
  bad bigint;
BEGIN
  IF NOT (EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM departments) OR EXISTS (SELECT 1 FROM documents)) THEN
    RETURN;   -- a brand-new database has nothing to migrate
  END IF;

  INSERT INTO organizations (name, slug, description, rules, skills, record_templates)
  SELECT COALESCE(NULLIF(o.name, ''), 'My Organization'), 'default',
         COALESCE(o.description, ''), COALESCE(o.rules, ''), o.skills, COALESCE(o.record_templates, '{}'::jsonb)
  FROM (SELECT 1) x LEFT JOIN organization o ON o.id = 1
  RETURNING id INTO default_org;

  UPDATE departments SET organization_id = default_org;

  -- The oldest admin becomes the organization owner. Other admins become organization admins.
  INSERT INTO organization_members (organization_id, user_id, org_role, department_id)
  SELECT default_org, u.id,
         CASE WHEN u.role = 'admin' THEN
           CASE WHEN u.id = (SELECT a.id FROM users a WHERE a.role = 'admin' ORDER BY a.created_at, a.id LIMIT 1)
                THEN 'owner' ELSE 'admin' END
         ELSE 'member' END,
         u.department_id
  FROM users u;

  -- 1. Workspaces that were saved on the server.
  INSERT INTO workspaces (organization_id, department_id, name, created_by, status, legacy_scope, legacy_id, created_at, updated_at)
  SELECT default_org, d.id, w.name, w.created_by,
         CASE WHEN d.id IS NOT NULL AND m.user_id IS NOT NULL THEN 'active' ELSE 'quarantined' END,
         w.scope, w.id, w.created_at, w.updated_at
  FROM workspaces_legacy w
  LEFT JOIN departments d ON d.id::text = w.scope
  LEFT JOIN organization_members m ON m.user_id = w.created_by AND m.department_id = d.id;

  INSERT INTO migration_quarantine (kind, organization_id, workspace_id, legacy_scope, legacy_id, reason)
  SELECT 'workspace', ws.organization_id, ws.id, ws.legacy_scope, ws.legacy_id,
         CASE WHEN ws.department_id IS NULL THEN 'Belonged to the old department-less admin scope: choose a department and an owner.'
              WHEN ws.created_by IS NULL THEN 'No creator was recorded: choose an owner.'
              ELSE 'The creator is no longer in this department: choose an owner.' END
  FROM workspaces ws
  LEFT JOIN workspaces_legacy w ON w.scope = ws.legacy_scope AND w.id = ws.legacy_id
  WHERE ws.status = 'quarantined';

  -- The department is only known when the old scope was a real department id.
  UPDATE workspaces ws SET department_id = d.id
  FROM departments d WHERE ws.status = 'quarantined' AND ws.department_id IS NULL AND d.id::text = ws.legacy_scope;

  -- 2. Rows that point at a workspace nobody ever saved on the server (for example the old 'default').
  CREATE TEMP TABLE _pairs ON COMMIT DROP AS
  SELECT DISTINCT s, i FROM (
    SELECT department_id::text AS s, workspace_id AS i FROM documents
    UNION ALL SELECT COALESCE(department_id::text, 'admin'), COALESCE(workspace_id, '__unassigned__') FROM uploaded_images
    UNION ALL SELECT COALESCE(department_id::text, 'admin'), COALESCE(workspace_id, '__unassigned__') FROM generated_images
    UNION ALL SELECT department_id::text, COALESCE(workspace_id, '__unassigned__') FROM reports
    UNION ALL SELECT scope, workspace_id FROM conversations
    UNION ALL SELECT scope, workspace_id FROM activity
  ) p;

  INSERT INTO workspaces (organization_id, department_id, name, status, legacy_scope, legacy_id)
  SELECT default_org, d.id,
         CASE WHEN p.i = '__unassigned__' THEN 'Unassigned (imported)' ELSE 'Imported: ' || left(p.i, 80) END,
         'quarantined', p.s, p.i
  FROM _pairs p
  LEFT JOIN departments d ON d.id::text = p.s
  WHERE NOT EXISTS (SELECT 1 FROM workspaces w WHERE w.legacy_scope = p.s AND w.legacy_id = p.i);

  INSERT INTO migration_quarantine (kind, organization_id, workspace_id, legacy_scope, legacy_id, reason)
  SELECT 'workspace', ws.organization_id, ws.id, ws.legacy_scope, ws.legacy_id,
         'Data refers to a workspace that was never saved on the server: choose an owner.'
  FROM workspaces ws
  WHERE ws.status = 'quarantined'
    AND NOT EXISTS (SELECT 1 FROM migration_quarantine q WHERE q.workspace_id = ws.id);

  -- 3. Owners: only the safe cases.
  INSERT INTO workspace_members (workspace_id, organization_id, user_id, role, added_by)
  SELECT ws.id, ws.organization_id, ws.created_by, 'owner', ws.created_by
  FROM workspaces ws
  WHERE ws.status = 'active' AND ws.created_by IS NOT NULL;

  -- 4. Stamp every row with its workspace and organization.
  UPDATE documents x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = x.department_id::text AND w.legacy_id = x.workspace_id;
  -- A chunk always inherits from its document, never from its own text column.
  UPDATE chunks c SET workspace_uid = d.workspace_uid, organization_id = d.organization_id
    FROM documents d WHERE d.id = c.document_id;
  UPDATE conversations x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = x.scope AND w.legacy_id = x.workspace_id;
  UPDATE activity x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = x.scope AND w.legacy_id = x.workspace_id;
  UPDATE reports x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = x.department_id::text AND w.legacy_id = COALESCE(x.workspace_id, '__unassigned__');
  UPDATE uploaded_images x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = COALESCE(x.department_id::text, 'admin') AND w.legacy_id = COALESCE(x.workspace_id, '__unassigned__');
  UPDATE generated_images x SET workspace_uid = w.id, organization_id = w.organization_id
    FROM workspaces w WHERE w.legacy_scope = COALESCE(x.department_id::text, 'admin') AND w.legacy_id = COALESCE(x.workspace_id, '__unassigned__');
  UPDATE datasets x SET workspace_uid = d.workspace_uid, organization_id = d.organization_id
    FROM documents d WHERE d.id = x.document_id;
  UPDATE structured_records x SET workspace_uid = d.workspace_uid, organization_id = d.organization_id
    FROM documents d WHERE d.id = x.document_id;

  -- A comparison between documents of two different workspaces can no longer exist.
  -- It is copied into the quarantine table (nothing is lost) and removed from the live table.
  INSERT INTO migration_quarantine (kind, organization_id, workspace_id, reason, payload)
  SELECT 'comparison', da.organization_id, da.workspace_uid,
         'Compared documents from two different workspaces, which is no longer allowed.',
         to_jsonb(c)
  FROM comparisons c
  JOIN documents da ON da.id = c.document_a
  JOIN documents db ON db.id = c.document_b
  WHERE da.workspace_uid IS DISTINCT FROM db.workspace_uid;

  DELETE FROM comparisons c USING documents da, documents db
  WHERE da.id = c.document_a AND db.id = c.document_b AND da.workspace_uid IS DISTINCT FROM db.workspace_uid;

  UPDATE comparisons c SET workspace_uid = d.workspace_uid, organization_id = d.organization_id
    FROM documents d WHERE d.id = c.document_a;

  -- Run logs: link them to a workspace only when the chat is known; otherwise only the organization.
  UPDATE agent_runs r SET workspace_uid = cv.workspace_uid, organization_id = cv.organization_id
    FROM conversations cv WHERE cv.scope = r.department_id::text AND cv.id = r.conversation_id;
  UPDATE agent_runs r SET organization_id = m.organization_id
    FROM organization_members m WHERE r.organization_id IS NULL AND m.user_id = r.user_id;
  UPDATE agent_runs r SET organization_id = d.organization_id
    FROM departments d WHERE r.organization_id IS NULL AND d.id = r.department_id;

  -- 5. Safety net: stop (and roll everything back) if any row was left without a workspace.
  SELECT (SELECT count(*) FROM documents WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM chunks WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM conversations WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM activity WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM reports WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM uploaded_images WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM generated_images WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM datasets WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM structured_records WHERE workspace_uid IS NULL)
       + (SELECT count(*) FROM comparisons WHERE workspace_uid IS NULL)
  INTO bad;
  IF bad > 0 THEN
    RAISE EXCEPTION 'Migration stopped: % rows could not be assigned to a workspace. Nothing was changed.', bad;
  END IF;
END $$;