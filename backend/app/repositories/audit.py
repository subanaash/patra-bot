"""Reads the audit trail. Always limited to the caller's own organization (it comes from the database, never the request)."""
from app.core.db import get_conn

MAX_LIMIT = 200


def search(user, action: str | None = None, actor_id: str | None = None, workspace_id: str | None = None,
           outcome: str | None = None, before_id: int | None = None, limit: int = 50) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    where, params = ["a.organization_id = %s"], [user.organization_id]
    if action:
        where.append("a.action LIKE %s")
        params.append(action.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if actor_id:
        where.append("a.actor_id = %s")
        params.append(actor_id)
    if workspace_id:
        where.append("a.workspace_id = %s")
        params.append(workspace_id)
    if outcome:
        where.append("a.outcome = %s")
        params.append(outcome)
    if before_id:
        where.append("a.id < %s")
        params.append(before_id)
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT a.id, a.action, a.outcome, a.actor_id::text AS actor_id, u.email AS actor_email,
                       a.workspace_id::text AS workspace_id, a.target_type, a.target_id, a.detail,
                       a.ip, a.request_id, (extract(epoch FROM a.created_at) * 1000)::bigint AS created_at
                FROM audit_logs a LEFT JOIN users u ON u.id = a.actor_id
                WHERE {' AND '.join(where)}
                ORDER BY a.id DESC LIMIT %s""",
            [*params, limit + 1],
        ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"events": rows, "next_before_id": rows[-1]["id"] if more and rows else None}