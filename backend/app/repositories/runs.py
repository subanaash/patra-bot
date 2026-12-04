import logging

from psycopg.types.json import Jsonb

from app.core.db import get_conn

logger = logging.getLogger(__name__)


def start_run(user, conversation_id, question, workspace_id=None):
    """Logs the start of an agent run, with the organization and (when known) the workspace."""
    try:
        with get_conn() as conn:
            return conn.execute(
                """INSERT INTO agent_runs (organization_id, workspace_id, department_id, user_id, conversation_id, question)
                   VALUES (%s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
                [user.organization_id, workspace_id or None, user.department_id, user.id, conversation_id, question[:2000]],
            ).fetchone()["id"]
    except Exception:
        logger.exception("Could not start run log")
        return None


def finish_run(run_id, intent, answer, status, error=None):
    if not run_id:
        return
    try:
        with get_conn() as conn:
            conn.execute(
                """UPDATE agent_runs SET intent = %s, answer = %s, status = %s, error = %s,
                          finished_at = now() WHERE id = %s""",
                [intent, (answer or "")[:4000], status, error, run_id],
            )
    except Exception:
        logger.exception("Could not finish run log")


def log_tool_call(run_id, tool_name, input_data, output_summary, status, duration_ms):
    try:
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO tool_calls (run_id, tool_name, input, output_summary, status, duration_ms)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [run_id, tool_name, Jsonb(input_data), output_summary, status, duration_ms],
            )
    except Exception:
        logger.exception("Could not log tool call")