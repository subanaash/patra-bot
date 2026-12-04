-- Downgrade of 0002: undoes the data backfill (the stamps on old rows, and the organization,
-- memberships and workspaces that were created from them). No document, chat, image, report,
-- dataset or user row is deleted.
--
-- SAFETY: it refuses to run if anything exists that 0002 did not create (a second organization,
-- a workspace made after the migration, shared members, workspace memory/agents/settings, invitations),
-- because removing those would destroy real work. Handle those by hand first.

DO $$
DECLARE t text;
BEGIN
  IF (SELECT count(*) FROM organizations) > 1
     OR EXISTS (SELECT 1 FROM workspaces WHERE legacy_scope IS NULL)
     OR EXISTS (SELECT 1 FROM workspace_members WHERE role <> 'owner')
     OR EXISTS (SELECT 1 FROM workspace_memory)
     OR EXISTS (SELECT 1 FROM workspace_agents)
     OR EXISTS (SELECT 1 FROM workspace_settings)
     OR EXISTS (SELECT 1 FROM invitations) THEN
    RAISE EXCEPTION 'Cannot downgrade 0002: data created after the migration exists (extra organizations, new or shared workspaces, memory, agents, settings or invitations). Nothing was changed.';
  END IF;

  -- Comparisons that 0002 moved into the quarantine are put back first, so nothing is lost.
  INSERT INTO comparisons
  SELECT (jsonb_populate_record(NULL::comparisons, q.payload)).*
  FROM migration_quarantine q
  WHERE q.kind = 'comparison' AND q.payload IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM comparisons c WHERE c.id = (q.payload ->> 'id')::uuid);

  FOREACH t IN ARRAY ARRAY['documents', 'chunks', 'conversations', 'activity', 'reports', 'generated_images',
                           'uploaded_images', 'datasets', 'structured_records', 'comparisons', 'agent_runs'] LOOP
    EXECUTE format('UPDATE %I SET workspace_uid = NULL, organization_id = NULL', t);
  END LOOP;

  DELETE FROM workspace_members;
  DELETE FROM workspaces;
  DELETE FROM organization_members;
  UPDATE departments SET organization_id = NULL;
  DELETE FROM migration_quarantine;
  DELETE FROM organizations;
END $$;