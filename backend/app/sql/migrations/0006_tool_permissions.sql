-- Stage 6: tool execution permissions and approval of tool calls. Only ADDS a column and widens one check.

-- 1. Each organization's choice per tool: {"save_report": "ask", "generate_image": "deny", ...}
--    Tools that are not listed use their built-in default (see app/agent/harness/permissions.py).
ALTER TABLE organizations ADD COLUMN tool_policies jsonb NOT NULL DEFAULT '{}'::jsonb;

-- 2. Any tool call can now wait in agent_actions for the owner's approval, not only emails and events.
ALTER TABLE agent_actions DROP CONSTRAINT IF EXISTS agent_actions_kind_check;
ALTER TABLE agent_actions ADD CONSTRAINT agent_actions_kind_check
  CHECK (kind IN ('send_email', 'create_event', 'tool_call'));

CREATE INDEX IF NOT EXISTS agent_actions_pending_tool
  ON agent_actions (user_id, created_at DESC) WHERE status = 'pending' AND kind = 'tool_call';