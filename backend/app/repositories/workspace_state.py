"""Chats and dashboard activity saved on the server, filed under real workspaces.

A person sees and changes a chat only through a row in workspace_members (see app/core/authz.py).
Department or organization-admin roles do not open a workspace. Workspaces themselves are created,
renamed and deleted through /api/workspaces (repositories/workspaces.py), not here.
"""
import uuid

from psycopg.types.json import Jsonb

from app.core.authz import WORKSPACE_PERMISSIONS, list_my_workspaces, require_workspace
from app.core.db import get_conn

MAX_CONVERSATIONS = 500
MAX_ACTIVITY = 1000


def _clean_messages(messages: list[dict]) -> list[dict]:
    """Image thumbnails are big and only useful in the browser that made them."""
    out = []
    for m in messages:
        m = dict(m)
        atts = m.get("attachments")
        if isinstance(atts, list):
            m["attachments"] = [
                {k: v for k, v in a.items() if k != "thumb"} for a in atts if isinstance(a, dict)
            ]
        out.append(m)
    return out


def _uuid_or_none(value) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        return None


# ---- read everything for the first load and for every refresh --------------------------


def load_state(user) -> dict:
    """The workspaces the person belongs to, and the chats and activity inside them."""
    mine = list_my_workspaces(user)
    workspaces = [{"id": w["id"], "name": w["name"]} for w in mine]
    ids = [w["id"] for w in mine]
    if not ids:
        return {"workspaces": [], "conversations": [], "activity": []}
    with get_conn() as conn:
        conversations = conn.execute(
            """SELECT id, workspace_id::text AS workspace_id, title, pinned, document_ids, messages, created_at,
                      (extract(epoch FROM updated_at) * 1000)::bigint AS rev
               FROM conversations WHERE workspace_id = ANY(%s::uuid[])
               ORDER BY updated_at DESC LIMIT %s""",
            [ids, MAX_CONVERSATIONS],
        ).fetchall()
        activity = conn.execute(
            """SELECT id, ts, type, label, workspace_id::text AS workspace_id
               FROM activity WHERE workspace_id = ANY(%s::uuid[]) ORDER BY ts DESC LIMIT %s""",
            [ids, MAX_ACTIVITY],
        ).fetchall()
    return {"workspaces": workspaces, "conversations": conversations, "activity": activity}


# ---- conversations ---------------------------------------------------------------------


def save_conversation(user, conversation_id: str, workspace_id: str, title: str, pinned: bool,
                      document_ids: list[str], messages: list[dict]) -> int:
    """Create or update one chat. Returns its new version number (milliseconds).
    Raises authz.NotFound / authz.Forbidden when the person may not chat in that workspace."""
    access = require_workspace(user, workspace_id, "chat")
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO conversations (workspace_id, organization_id, id, owner_id, title, pinned, document_ids, messages)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (workspace_id, id) DO UPDATE SET
                 title = EXCLUDED.title, pinned = EXCLUDED.pinned,
                 document_ids = EXCLUDED.document_ids, messages = EXCLUDED.messages, updated_at = now()
               RETURNING (extract(epoch FROM updated_at) * 1000)::bigint AS rev""",
            [
                access.workspace_id, access.organization_id, conversation_id, user.id,
                title.strip()[:200] or "New chat", pinned, Jsonb(document_ids), Jsonb(_clean_messages(messages)),
            ],
        ).fetchone()
    return row["rev"]


def delete_conversation(user, conversation_id: str) -> None:
    """Deletes the chat from the person's own workspaces. Only its starter, a workspace owner/admin
    or a manager account may delete someone else's chat."""
    mine = {w["id"]: w for w in list_my_workspaces(user)}
    if not mine:
        return
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT workspace_id::text AS workspace_id, owner_id::text AS owner_id
               FROM conversations WHERE id = %s AND workspace_id = ANY(%s::uuid[])""",
            [conversation_id, list(mine)],
        ).fetchall()
        for row in rows:  # already gone = nothing to do
            role_may_manage = "manage_conversations_any" in WORKSPACE_PERMISSIONS.get(
                mine[row["workspace_id"]]["role"], frozenset())
            if row["owner_id"] and row["owner_id"] != user.id and not (role_may_manage or user.can("delete_any")):
                raise PermissionError("Only the person who started this chat (or a manager) can delete it.")
            conn.execute(
                "DELETE FROM conversations WHERE workspace_id = %s AND id = %s", [row["workspace_id"], conversation_id]
            )


# ---- dashboard activity ----------------------------------------------------------------


def add_activity(user, items: list[dict]) -> None:
    """Saves activity entries for workspaces the person belongs to. Entries for any other workspace are ignored."""
    if not items:
        return
    org_of = {w["id"]: user.organization_id for w in list_my_workspaces(user)}
    rows = []
    for i in items:
        ws = _uuid_or_none(i.get("workspace_id"))
        if ws in org_of:
            rows.append((ws, org_of[ws], i["id"], i["ts"], i["type"], i["label"], user.id))
    if not rows:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO activity (workspace_id, organization_id, id, ts, type, label, user_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (workspace_id, id) DO NOTHING""",
                rows,
            )