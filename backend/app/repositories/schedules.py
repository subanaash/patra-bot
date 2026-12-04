"""Database access for Google connections, scheduled tasks, their runs, and prepared actions.

Tasks and actions belong to ONE person: every query filters on user_id, so nobody (not even an
organization admin) can read or change someone else's. The scheduler works with the same functions
through claim_due(), which uses row locks so that two servers never run the same task twice."""
from psycopg.types.json import Jsonb

from app.core.authz import as_uuid
from app.core.config import settings
from app.core.db import get_conn

TASK_COLS = """id::text AS id, organization_id::text AS organization_id, workspace_id::text AS workspace_id,
    user_id::text AS user_id, title, instruction, recurrence, timezone, anchor_at, next_run_at, status, mode,
    document_ids, language, auto_approve, allowed_recipients, last_run_at, last_status,
    consecutive_failures, created_at, updated_at"""

ACTION_COLS = """id::text AS id, organization_id::text AS organization_id, user_id::text AS user_id,
    workspace_id::text AS workspace_id, task_id::text AS task_id, kind, payload, summary, status,
    auto_approved, result, error, created_at, expires_at, decided_at, executed_at"""

EDITABLE = {
    "title", "instruction", "recurrence", "timezone", "anchor_at", "next_run_at", "status",
    "auto_approve", "allowed_recipients", "mode", "document_ids", "workspace_id", "language",
}


# ---- Google connection ---------------------------------------------------------------------


def get_connection(user_id: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT user_id::text AS user_id, google_email, refresh_token_enc, scopes, created_at "
            "FROM google_connections WHERE user_id = %s",
            [user_id],
        ).fetchone()


def save_connection(user_id: str, google_email: str, refresh_token_enc: str, scopes: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO google_connections (user_id, google_email, refresh_token_enc, scopes)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (user_id) DO UPDATE
               SET google_email = EXCLUDED.google_email, refresh_token_enc = EXCLUDED.refresh_token_enc,
                   scopes = EXCLUDED.scopes, updated_at = now()""",
            [user_id, google_email, refresh_token_enc, scopes],
        )


def delete_connection(user_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM google_connections WHERE user_id = %s", [user_id])


# ---- scheduled tasks -----------------------------------------------------------------------


def count_open_tasks(user_id: str) -> int:
    with get_conn() as conn:
        return conn.execute(
            "SELECT count(*) AS n FROM scheduled_tasks WHERE user_id = %s AND status IN ('active', 'paused')",
            [user_id],
        ).fetchone()["n"]


def create_task(user, *, workspace_id, title, instruction, recurrence, timezone, anchor_at, mode,
                document_ids, language) -> dict:
    with get_conn() as conn:
        return conn.execute(
            f"""INSERT INTO scheduled_tasks (organization_id, workspace_id, user_id, title, instruction, recurrence,
                    timezone, anchor_at, next_run_at, mode, document_ids, language)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING {TASK_COLS}""",
            [user.organization_id, workspace_id, user.id, title, instruction, recurrence, timezone,
             anchor_at, anchor_at, mode, list(document_ids or []), language],
        ).fetchone()


def list_tasks(user_id: str) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(
            f"SELECT {TASK_COLS} FROM scheduled_tasks WHERE user_id = %s ORDER BY created_at DESC", [user_id]
        ).fetchall()


def get_task(user_id: str, task_id) -> dict:
    tid = as_uuid(task_id, "Task")
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT {TASK_COLS} FROM scheduled_tasks WHERE id = %s AND user_id = %s", [tid, user_id]
        ).fetchone()
    if not row:
        raise LookupError("Task not found.")
    return row


def update_task(user_id: str, task_id, fields: dict) -> dict:
    tid = as_uuid(task_id, "Task")
    fields = {k: v for k, v in fields.items() if k in EDITABLE}
    if not fields:
        return get_task(user_id, tid)
    sets = ", ".join(f"{k} = %s" for k in fields)
    with get_conn() as conn:
        row = conn.execute(
            f"UPDATE scheduled_tasks SET {sets}, updated_at = now() WHERE id = %s AND user_id = %s "
            f"RETURNING {TASK_COLS}",
            [*fields.values(), tid, user_id],
        ).fetchone()
    if not row:
        raise LookupError("Task not found.")
    return row


def delete_task(user_id: str, task_id) -> None:
    tid = as_uuid(task_id, "Task")
    with get_conn() as conn:
        done = conn.execute("DELETE FROM scheduled_tasks WHERE id = %s AND user_id = %s", [tid, user_id])
        if done.rowcount == 0:
            raise LookupError("Task not found.")


def claim_due(limit: int) -> list[dict]:
    """Takes up to `limit` due tasks and locks them. FOR UPDATE SKIP LOCKED lets several servers share the work
    without ever picking the same task; the lock also expires by itself if a server dies mid-run."""
    with get_conn() as conn:
        return conn.execute(
            f"""UPDATE scheduled_tasks SET locked_until = now() + make_interval(mins => %s)
                WHERE id IN (
                    SELECT id FROM scheduled_tasks
                    WHERE status = 'active' AND next_run_at <= now()
                      AND (locked_until IS NULL OR locked_until < now())
                    ORDER BY next_run_at LIMIT %s FOR UPDATE SKIP LOCKED)
                RETURNING {TASK_COLS}""",
            [settings.scheduler_lock_minutes, limit],
        ).fetchall()


def claim_one(user_id: str, task_id) -> dict | None:
    """Locks one task for a manual 'run now'. None when it is already running or cannot run."""
    tid = as_uuid(task_id, "Task")
    with get_conn() as conn:
        return conn.execute(
            f"""UPDATE scheduled_tasks SET locked_until = now() + make_interval(mins => %s)
                WHERE id = %s AND user_id = %s AND status IN ('active', 'paused')
                  AND (locked_until IS NULL OR locked_until < now())
                RETURNING {TASK_COLS}""",
            [settings.scheduler_lock_minutes, tid, user_id],
        ).fetchone()


def finish_task(task_id: str, *, ok: bool, advance: bool, next_run_at=None, status: str = "active") -> None:
    """Records the result of a run and unlocks the task. advance=False (manual run) leaves the schedule alone."""
    with get_conn() as conn:
        if advance:
            conn.execute(
                """UPDATE scheduled_tasks SET last_run_at = now(), last_status = %s, locked_until = NULL,
                       consecutive_failures = CASE WHEN %s THEN 0 ELSE consecutive_failures + 1 END,
                       next_run_at = %s, status = %s, updated_at = now() WHERE id = %s""",
                ["ok" if ok else "error", ok, next_run_at, status, task_id],
            )
        else:
            conn.execute(
                """UPDATE scheduled_tasks SET last_run_at = now(), last_status = %s, locked_until = NULL,
                       updated_at = now() WHERE id = %s""",
                ["ok" if ok else "error", task_id],
            )


def start_task_run(task_id: str, trigger: str) -> str:
    with get_conn() as conn:
        return conn.execute(
            "INSERT INTO scheduled_runs (task_id, trigger) VALUES (%s, %s) RETURNING id::text AS id",
            [task_id, trigger],
        ).fetchone()["id"]


def finish_task_run(run_row_id: str, *, ok: bool, output: str | None, error: str | None,
                    actions: int, run_id: str | None) -> None:
    with get_conn() as conn:
        conn.execute(
            """UPDATE scheduled_runs SET status = %s, finished_at = now(), output = %s, error = %s,
                   actions_created = %s, run_id = %s WHERE id = %s""",
            ["ok" if ok else "error", (output or "")[:20000], (error or None), actions, run_id, run_row_id],
        )


def list_task_runs(user_id: str, task_id, limit: int = 20) -> list[dict]:
    get_task(user_id, task_id)   # proves the task is yours
    with get_conn() as conn:
        return conn.execute(
            """SELECT id::text AS id, trigger, status, started_at, finished_at, output, error, actions_created
               FROM scheduled_runs WHERE task_id = %s ORDER BY started_at DESC LIMIT %s""",
            [as_uuid(task_id, "Task"), limit],
        ).fetchall()


# ---- prepared actions (emails and calendar events) -------------------------------------------


def create_action(user, *, kind, payload, summary, status, auto_approved=False, task_id=None,
                  run_id=None, workspace_id=None) -> dict:
    with get_conn() as conn:
        return conn.execute(
            f"""INSERT INTO agent_actions (organization_id, user_id, workspace_id, task_id, run_id, kind, payload,
                    summary, status, auto_approved, decided_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        CASE WHEN %s = 'approved' THEN now() END,
                        now() + make_interval(hours => %s))
                RETURNING {ACTION_COLS}""",
            [user.organization_id, user.id, workspace_id, task_id, run_id, kind, Jsonb(payload), summary[:500],
             status, auto_approved, status, settings.action_expiry_hours],
        ).fetchone()


def list_actions(user_id: str, status: str | None = None, limit: int = 50) -> list[dict]:
    where, params = "user_id = %s", [user_id]
    if status:
        where += " AND status = %s"
        params.append(status)
    with get_conn() as conn:
        return conn.execute(
            f"SELECT {ACTION_COLS} FROM agent_actions WHERE {where} ORDER BY created_at DESC LIMIT %s",
            [*params, limit],
        ).fetchall()


def get_action(user_id: str, action_id) -> dict:
    aid = as_uuid(action_id, "Action")
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT {ACTION_COLS} FROM agent_actions WHERE id = %s AND user_id = %s", [aid, user_id]
        ).fetchone()
    if not row:
        raise LookupError("Action not found.")
    return row


def claim_action(user_id: str, action_id) -> dict | None:
    """pending -> approved in ONE statement, so a double click or two tabs can never send an email twice."""
    aid = as_uuid(action_id, "Action")
    with get_conn() as conn:
        return conn.execute(
            f"""UPDATE agent_actions SET status = 'approved', decided_at = now()
                WHERE id = %s AND user_id = %s AND status = 'pending' AND expires_at > now()
                RETURNING {ACTION_COLS}""",
            [aid, user_id],
        ).fetchone()


def reject_action(user_id: str, action_id) -> dict | None:
    aid = as_uuid(action_id, "Action")
    with get_conn() as conn:
        return conn.execute(
            f"""UPDATE agent_actions SET status = 'rejected', decided_at = now()
                WHERE id = %s AND user_id = %s AND status = 'pending' RETURNING {ACTION_COLS}""",
            [aid, user_id],
        ).fetchone()


def finish_action(action_id: str, status: str, result: dict | None, error: str | None) -> dict:
    with get_conn() as conn:
        return conn.execute(
            f"""UPDATE agent_actions SET status = %s, result = %s, error = %s,
                    executed_at = CASE WHEN %s = 'executed' THEN now() END
                WHERE id = %s RETURNING {ACTION_COLS}""",
            [status, Jsonb(result) if result else None, error, status, action_id],
        ).fetchone()


def expire_old_actions() -> int:
    with get_conn() as conn:
        return conn.execute(
            "UPDATE agent_actions SET status = 'expired' WHERE status = 'pending' AND expires_at <= now()"
        ).rowcount