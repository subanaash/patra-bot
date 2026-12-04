DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM agent_actions WHERE kind = 'tool_call') THEN
    RAISE EXCEPTION 'Refusing to roll back 0006: agent_actions still holds tool_call rows. Export or delete them first.';
  END IF;
END $$;

DROP INDEX IF EXISTS agent_actions_pending_tool;
ALTER TABLE agent_actions DROP CONSTRAINT IF EXISTS agent_actions_kind_check;
ALTER TABLE agent_actions ADD CONSTRAINT agent_actions_kind_check CHECK (kind IN ('send_email', 'create_event'));
ALTER TABLE organizations DROP COLUMN IF EXISTS tool_policies;