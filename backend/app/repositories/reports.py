from psycopg.types.json import Jsonb

from app.core import authz
from app.core.db import get_conn
from app.repositories.scope import as_uuid, scope_sql


def save_report(user, run_id, title, kind, content, data, workspace_id=None):
    """Saves a report inside a workspace the user may chat in. The organization and department
    come from the workspace, never from the request."""
    access = authz.require_workspace(user, workspace_id, "chat")   # NotFound / Forbidden if not allowed
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO reports (organization_id, department_id, title, kind, content, data, created_by, run_id, workspace_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
            [
                access.organization_id, access.department_id, title[:200], kind[:40], content,
                Jsonb(data) if data else None, user.id, run_id, access.workspace_id,
            ],
        ).fetchone()["id"]


def list_reports(user, limit=50):
    where, params = scope_sql(user, "r")
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT r.id::text AS id, r.title, r.kind, r.workspace_id, r.created_at
                FROM reports r WHERE {where} ORDER BY r.created_at DESC LIMIT %s""",
            [*params, limit],
        ).fetchall()


def get_report(user, report_id):
    try:
        rid = as_uuid(report_id)
    except LookupError:
        raise LookupError("Report not found.")
    where, params = scope_sql(user, "r")
    with get_conn() as conn:
        row = conn.execute(
            f"""SELECT r.id::text AS id, r.title, r.kind, r.content, r.data, r.workspace_id, r.created_at
                FROM reports r WHERE r.id = %s AND {where}""",
            [rid, *params],
        ).fetchone()
    if not row:
        raise LookupError("Report not found.")
    return row

def _check_can_change(conn, user, rid):
    where, params = scope_sql(user, "r")
    row = conn.execute(
        f"SELECT r.created_by::text AS created_by FROM reports r WHERE r.id = %s AND {where}",
        [rid, *params],
    ).fetchone()
    if not row:
        raise LookupError("Report not found.")
    mine = bool(row["created_by"]) and row["created_by"] == user.id
    if not (user.can("delete_any") or (user.can("delete_own") and mine)):
        raise PermissionError("You can only change reports you created (or ask a manager).")


def update_report(user, report_id, title=None, content=None):
    try:
        rid = as_uuid(report_id)
    except LookupError:
        raise LookupError("Report not found.")
    with get_conn() as conn:
        _check_can_change(conn, user, rid)
        conn.execute(
            "UPDATE reports SET title = COALESCE(%s, title), content = COALESCE(%s, content) WHERE id = %s",
            [title.strip()[:200] if title else None, content, rid],
        )
    return get_report(user, report_id)


def delete_report(user, report_id):
    try:
        rid = as_uuid(report_id)
    except LookupError:
        raise LookupError("Report not found.")
    with get_conn() as conn:
        _check_can_change(conn, user, rid)
        conn.execute("DELETE FROM reports WHERE id = %s", [rid])