"""Workspace management: create, rename, delete, members, invitations, ownership transfer, settings.

Rules this file enforces (the database enforces the same ones again with foreign keys and a unique index):
  * The organization always comes from the signed-in user (Principal), never from the request.
  * A workspace the person may not know about is reported as NotFound (404), the same as a missing one.
  * Workspace ROLES decide what a member may do. Organization admins (and a department admin, for their own
    department) may manage membership and recover ownership, but that never lets them read workspace data,
    and they can never invite or add THEMSELVES.
  * Every change writes its audit row inside the same transaction, so a change and its audit trail
    are saved together or not at all.
"""
import json
from datetime import datetime, timezone
from app.core import request_context
import psycopg.errors
from psycopg.types.json import Jsonb

from app.core.authz import (
    ASSIGNABLE_ROLES, WORKSPACE_PERMISSIONS, Forbidden, NotFound, as_uuid, list_my_workspaces,
    require_department_in_org,
)
from app.core.db import get_conn
from app.core.security import Principal
from app.repositories.admin import Conflict

MAX_SETTINGS_BYTES = 20_000


# ---- small helpers ------------------------------------------------------------------------


def _name(value: str) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise ValueError("Workspace name is required.")
    if len(value) > 120:
        raise ValueError("Workspace name must be 120 characters or fewer.")
    return value


def _audit(conn, actor: Principal, action: str, workspace_id, target_type=None, target_id=None, detail=None) -> None:
    ctx = request_context.snapshot()
    conn.execute(
        """INSERT INTO audit_logs (organization_id, workspace_id, actor_id, action, target_type, target_id,
                                   detail, ip, request_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)""",
        [actor.organization_id, str(workspace_id), actor.id, action, target_type,
         str(target_id) if target_id else None, json.dumps(detail or {}, default=str),
         ctx["ip"], ctx["request_id"]],
    )


def _load(conn, actor: Principal, workspace_id, lock: bool = False) -> dict:
    """Finds the workspace for this person or raises NotFound.

    Visible only when it is in the person's own organization, active, and the person is either a member
    or the organization/department admin responsible for it.
    """
    ws_id = as_uuid(workspace_id, "Workspace")
    row = conn.execute(
        """SELECT w.id::text AS id, w.organization_id::text AS organization_id, w.department_id::text AS department_id,
                  w.name, w.description, w.visibility, w.status, m.role
           FROM workspaces w
           LEFT JOIN workspace_members m ON m.workspace_id = w.id AND m.user_id = %s
           WHERE w.id = %s AND w.organization_id = %s"""
        + (" FOR UPDATE OF w" if lock else ""),
        [actor.id, ws_id, actor.organization_id],
    ).fetchone()
    if not row or row["status"] != "active":
        raise NotFound("Workspace not found.")
    row["admin_path"] = actor.manages_department(row["department_id"])
    if row["role"] is None and not row["admin_path"]:
        raise NotFound("Workspace not found.")
    return row


def _allows(ws: dict, permission: str) -> bool:
    return ws["role"] is not None and permission in WORKSPACE_PERMISSIONS[ws["role"]]


def _need(ws: dict, permission: str) -> None:
    if not _allows(ws, permission):
        raise Forbidden("Your role in this workspace does not allow this.")


def _can_manage_members(ws: dict) -> bool:
    return _allows(ws, "manage_members") or ws["admin_path"]


def _is_privileged(ws: dict) -> bool:
    """Owner, or an organization/department admin: the only ones who may touch workspace admins."""
    return ws["role"] == "owner" or ws["admin_path"]


def _need_manage_members(ws: dict) -> None:
    if not _can_manage_members(ws):
        raise Forbidden("Your role in this workspace does not allow this.")


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# ---- create / list / read / rename / delete ---------------------------------------------------


def create_workspace(actor: Principal, name: str, description: str = "", department_id: str | None = None) -> dict:
    if not actor.can("upload"):
        raise Forbidden("Your account role does not allow creating workspaces.")
    name = _name(name)
    description = (description or "").strip()[:1000]
    if department_id:
        dept_id = require_department_in_org(actor, department_id)        # 404 for another organization's department
        if dept_id != actor.department_id and not actor.is_admin:
            raise Forbidden("You can only create workspaces in your own department.")
    elif actor.department_id:
        dept_id = actor.department_id
    else:
        raise ValueError("department_id is required.")
    with get_conn() as conn:
        ws_id = conn.execute(
            """INSERT INTO workspaces (organization_id, department_id, name, description, created_by)
               VALUES (%s, %s, %s, %s, %s) RETURNING id::text AS id""",
            [actor.organization_id, dept_id, name, description, actor.id],
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO workspace_members (workspace_id, organization_id, user_id, role, added_by) VALUES (%s, %s, %s, 'owner', %s)",
            [ws_id, actor.organization_id, actor.id, actor.id],
        )
        conn.execute(
            "INSERT INTO workspace_settings (workspace_id, organization_id, updated_by) VALUES (%s, %s, %s)",
            [ws_id, actor.organization_id, actor.id],
        )
        _audit(conn, actor, "workspace.create", ws_id, "workspace", ws_id, {"name": name, "department_id": dept_id})
    return get_workspace(actor, ws_id)


def list_workspaces(actor: Principal) -> list[dict]:
    """Only workspaces where the person has a membership row. Department or admin role is not enough."""
    rows = list_my_workspaces(actor)
    if rows:
        with get_conn() as conn:
            vis = {r["id"]: r["visibility"] for r in conn.execute(
                "SELECT id::text AS id, visibility FROM workspaces WHERE id = ANY(%s::uuid[])", [[r["id"] for r in rows]]
            ).fetchall()}
        for r in rows:
            r["visibility"] = vis.get(r["id"], "private")
    return rows


def get_workspace(actor: Principal, workspace_id: str) -> dict:
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id)
        owner = conn.execute(
            """SELECT u.id::text AS id, u.name, u.email FROM workspace_members m JOIN users u ON u.id = m.user_id
               WHERE m.workspace_id = %s AND m.role = 'owner'""", [ws["id"]],
        ).fetchone()
        members = conn.execute("SELECT count(*) AS n FROM workspace_members WHERE workspace_id = %s", [ws["id"]]).fetchone()["n"]
    return {
        "id": ws["id"], "name": ws["name"], "description": ws["description"], "department_id": ws["department_id"],
        "visibility": ws["visibility"], "my_role": ws["role"], "admin_view_only": ws["role"] is None,   # an administrator who is not a member: metadata and membership only
        "owner": owner, "member_count": members,
    }


def rename_workspace(actor: Principal, workspace_id: str, name: str | None, description: str | None) -> dict:
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need(ws, "manage_settings")
        new_name = _name(name) if name is not None else ws["name"]
        new_desc = description.strip()[:1000] if description is not None else ws["description"]
        conn.execute("UPDATE workspaces SET name = %s, description = %s, updated_at = now() WHERE id = %s",
                     [new_name, new_desc, ws["id"]])
        _audit(conn, actor, "workspace.rename", ws["id"], "workspace", ws["id"], {"from": ws["name"], "to": new_name})
    return get_workspace(actor, workspace_id)


def delete_workspace(actor: Principal, workspace_id: str, confirm_name: str | None) -> None:
    """Only the owner deletes, and only by typing the exact workspace name. Documents, chats, images, memory
    and members go with it (foreign keys); the audit log and run logs stay."""
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need(ws, "delete_workspace")
        if " ".join((confirm_name or "").split()) != ws["name"]:
            raise ValueError("Type the exact workspace name to confirm deletion.")
        counts = conn.execute(
            """SELECT (SELECT count(*) FROM workspace_members WHERE workspace_id = %(w)s) AS members,
                      (SELECT count(*) FROM documents WHERE workspace_id = %(w)s) AS documents,
                      (SELECT count(*) FROM conversations WHERE workspace_id = %(w)s) AS conversations""",
            {"w": ws["id"]},
        ).fetchone()
        _audit(conn, actor, "workspace.delete", ws["id"], "workspace", ws["id"], {"name": ws["name"], **counts})
        conn.execute("DELETE FROM workspaces WHERE id = %s AND organization_id = %s", [ws["id"], actor.organization_id])


# ---- settings -----------------------------------------------------------------------------------


def get_settings(actor: Principal, workspace_id: str) -> dict:
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id)
        if ws["role"] is None:
            raise Forbidden("Only workspace members can read workspace settings.")
        row = conn.execute("SELECT instructions, settings FROM workspace_settings WHERE workspace_id = %s", [ws["id"]]).fetchone()
    return {"visibility": ws["visibility"], "instructions": row["instructions"] if row else "",
            "settings": row["settings"] if row else {}}


def update_settings(actor: Principal, workspace_id: str, instructions: str | None, settings: dict | None,
                    visibility: str | None) -> dict:
    if visibility is not None and visibility not in ("private", "shared"):
        raise ValueError("visibility must be 'private' or 'shared'.")
    if settings is not None:
        if not isinstance(settings, dict) or len(json.dumps(settings)) > MAX_SETTINGS_BYTES:
            raise ValueError("settings must be a small JSON object.")
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need(ws, "manage_settings")
        if visibility == "private" and ws["visibility"] != "private":
            others = conn.execute(
                """SELECT (SELECT count(*) FROM workspace_members WHERE workspace_id = %(w)s AND role <> 'owner')
                        + (SELECT count(*) FROM invitations WHERE workspace_id = %(w)s AND status = 'pending'
                           AND expires_at > now()) AS n""", {"w": ws["id"]},
            ).fetchone()["n"]
            if others:
                raise Conflict("Remove the other members and cancel pending invitations before making this workspace private.")
        if visibility and visibility != ws["visibility"]:
            conn.execute("UPDATE workspaces SET visibility = %s, updated_at = now() WHERE id = %s", [visibility, ws["id"]])
            _audit(conn, actor, "workspace.visibility", ws["id"], "workspace", ws["id"],
                   {"from": ws["visibility"], "to": visibility})
        conn.execute(
            """INSERT INTO workspace_settings (workspace_id, organization_id, instructions, settings, updated_by)
               VALUES (%(w)s, %(o)s, COALESCE(%(i)s, ''), COALESCE(%(s)s, '{}'::jsonb), %(u)s)
               ON CONFLICT (workspace_id) DO UPDATE SET
                 instructions = COALESCE(%(i)s, workspace_settings.instructions),
                 settings = COALESCE(%(s)s, workspace_settings.settings),
                 updated_by = %(u)s, updated_at = now()""",
            {"w": ws["id"], "o": actor.organization_id, "i": instructions[:4000] if instructions is not None else None,
             "s": Jsonb(settings) if settings is not None else None, "u": actor.id},
        )
        if instructions is not None or settings is not None:
            _audit(conn, actor, "workspace.settings", ws["id"], "workspace", ws["id"],
                   {"instructions_changed": instructions is not None, "settings_changed": settings is not None})
    return get_settings(actor, workspace_id)


# ---- members ------------------------------------------------------------------------------------


def list_members(actor: Principal, workspace_id: str) -> list[dict]:
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id)
        return conn.execute(
            """SELECT u.id::text AS id, u.email, u.name, m.role, m.created_at
               FROM workspace_members m JOIN users u ON u.id = m.user_id
               WHERE m.workspace_id = %s
               ORDER BY (m.role = 'owner') DESC, lower(u.name)""", [ws["id"]],
        ).fetchall()


def _target_member(conn, ws: dict, user_id) -> dict:
    uid = as_uuid(user_id, "Member")
    row = conn.execute(
        "SELECT user_id::text AS user_id, role FROM workspace_members WHERE workspace_id = %s AND user_id = %s FOR UPDATE",
        [ws["id"], uid],
    ).fetchone()
    if not row:
        raise NotFound("Member not found.")
    return row


def update_member_role(actor: Principal, workspace_id: str, user_id: str, role: str) -> list[dict]:
    if role not in ASSIGNABLE_ROLES:
        raise ValueError("Role must be admin, member or viewer. Use ownership transfer to change the owner.")
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need_manage_members(ws)
        target = _target_member(conn, ws, user_id)
        if target["user_id"] == actor.id:
            raise Conflict("You cannot change your own role.")
        if target["role"] == "owner":
            raise Conflict("The owner's role changes only through ownership transfer.")
        if (role == "admin" or target["role"] == "admin") and not _is_privileged(ws):
            raise Forbidden("Only the workspace owner can grant or change the admin role.")
        conn.execute("UPDATE workspace_members SET role = %s WHERE workspace_id = %s AND user_id = %s",
                     [role, ws["id"], target["user_id"]])
        _audit(conn, actor, "member.role_change", ws["id"], "user", target["user_id"], {"from": target["role"], "to": role})
    return list_members(actor, workspace_id)


def remove_member(actor: Principal, workspace_id: str, user_id: str) -> None:
    """Removes someone, or lets a non-owner leave. The owner can never be removed (transfer ownership first)."""
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        target = _target_member(conn, ws, user_id)
        leaving = target["user_id"] == actor.id
        if not leaving:
            _need_manage_members(ws)
            if target["role"] == "admin" and not _is_privileged(ws):
                raise Forbidden("Only the workspace owner can remove a workspace admin.")
        if target["role"] == "owner":
            raise Conflict("The owner cannot be removed. Transfer ownership first.")
        conn.execute("DELETE FROM workspace_members WHERE workspace_id = %s AND user_id = %s", [ws["id"], target["user_id"]])
        _audit(conn, actor, "member.leave" if leaving else "member.remove", ws["id"], "user", target["user_id"],
               {"role": target["role"]})


# ---- invitations ---------------------------------------------------------------------------------

_INVITATION_SELECT = """SELECT i.id::text AS id, i.workspace_id::text AS workspace_id, w.name AS workspace_name,
       i.invited_user_id::text AS invited_user_id, u.email AS invited_email, u.name AS invited_name,
       i.role, i.status, i.expires_at, i.created_at, i.responded_at, ib.name AS invited_by_name
FROM invitations i
JOIN workspaces w ON w.id = i.workspace_id
JOIN users u ON u.id = i.invited_user_id
LEFT JOIN users ib ON ib.id = i.invited_by"""


def invite(actor: Principal, workspace_id: str, email: str, role: str) -> dict:
    if role not in ASSIGNABLE_ROLES:
        raise ValueError("Role must be admin, member or viewer.")
    email = (email or "").strip().lower()
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need_manage_members(ws)
        if ws["visibility"] != "shared":
            raise Conflict("This workspace is private. Make it shared before inviting people.")
        if role == "admin" and not _is_privileged(ws):
            raise Forbidden("Only the workspace owner can invite someone as admin.")
        # Only people of the SAME organization can be found. Another organization's user looks like a typo.
        person = conn.execute(
            """SELECT u.id::text AS id FROM users u
               JOIN organization_members m ON m.user_id = u.id AND m.organization_id = %s
               WHERE lower(u.email) = %s AND u.active""", [actor.organization_id, email],
        ).fetchone()
        if not person:
            raise NotFound("No active person with that email in your organization.")
        if person["id"] == actor.id:
            raise Conflict("You cannot invite yourself.")
        if conn.execute("SELECT 1 FROM workspace_members WHERE workspace_id = %s AND user_id = %s",
                        [ws["id"], person["id"]]).fetchone():
            raise Conflict("That person is already a member.")
        conn.execute(
            """UPDATE invitations SET status = 'expired'
               WHERE workspace_id = %s AND invited_user_id = %s AND status = 'pending' AND expires_at <= now()""",
            [ws["id"], person["id"]],
        )
        try:
            inv_id = conn.execute(
                """INSERT INTO invitations (organization_id, workspace_id, invited_user_id, role, invited_by)
                   VALUES (%s, %s, %s, %s, %s) RETURNING id::text AS id""",
                [actor.organization_id, ws["id"], person["id"], role, actor.id],
            ).fetchone()["id"]
        except psycopg.errors.UniqueViolation:
            raise Conflict("That person already has a pending invitation.")
        _audit(conn, actor, "invitation.create", ws["id"], "invitation", inv_id, {"invited_user_id": person["id"], "role": role})
        return conn.execute(_INVITATION_SELECT + " WHERE i.id = %s", [inv_id]).fetchone()


def list_workspace_invitations(actor: Principal, workspace_id: str) -> list[dict]:
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id)
        _need_manage_members(ws)
        return conn.execute(_INVITATION_SELECT + " WHERE i.workspace_id = %s ORDER BY i.created_at DESC LIMIT 200",
                            [ws["id"]]).fetchall()


def revoke_invitation(actor: Principal, workspace_id: str, invitation_id: str) -> None:
    inv_id = as_uuid(invitation_id, "Invitation")
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        _need_manage_members(ws)
        row = conn.execute("SELECT status, role FROM invitations WHERE id = %s AND workspace_id = %s FOR UPDATE",
                           [inv_id, ws["id"]]).fetchone()
        if not row:
            raise NotFound("Invitation not found.")
        if row["status"] != "pending":
            raise Conflict(f"This invitation is already {row['status']}.")
        if row["role"] == "admin" and not _is_privileged(ws):
            raise Forbidden("Only the workspace owner can cancel an admin invitation.")
        conn.execute("UPDATE invitations SET status = 'revoked', responded_at = now() WHERE id = %s", [inv_id])
        _audit(conn, actor, "invitation.revoke", ws["id"], "invitation", inv_id)


def my_invitations(actor: Principal) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(
            _INVITATION_SELECT + """ WHERE i.invited_user_id = %s AND i.organization_id = %s
                                     AND i.status = 'pending' AND i.expires_at > now() AND w.status = 'active'
                                     ORDER BY i.created_at DESC""",
            [actor.id, actor.organization_id],
        ).fetchall()


def respond_to_invitation(actor: Principal, invitation_id: str, accept: bool) -> dict:
    """Only the invited person can answer. Anyone else, including admins and the inviter, gets NotFound."""
    inv_id = as_uuid(invitation_id, "Invitation")
    with get_conn() as conn:
        inv = conn.execute(
            """SELECT i.id::text AS id, i.workspace_id::text AS workspace_id, i.role, i.status, i.invited_by::text AS invited_by,
                      i.expires_at, w.visibility, w.status AS ws_status
               FROM invitations i JOIN workspaces w ON w.id = i.workspace_id
               WHERE i.id = %s AND i.invited_user_id = %s AND i.organization_id = %s FOR UPDATE OF i""",
            [inv_id, actor.id, actor.organization_id],
        ).fetchone()
        if not inv:
            raise NotFound("Invitation not found.")
        if inv["status"] != "pending":
            raise Conflict(f"This invitation is already {inv['status']}.")
        if _utc(inv["expires_at"]) <= datetime.now(timezone.utc):
            conn.execute("UPDATE invitations SET status = 'expired', responded_at = now() WHERE id = %s", [inv_id])
            conn.commit()    # keep the 'expired' mark even though we now refuse the request
            raise Conflict("This invitation has expired. Ask for a new one.")
        if accept and (inv["ws_status"] != "active" or inv["visibility"] != "shared"):
            conn.execute("UPDATE invitations SET status = 'revoked', responded_at = now() WHERE id = %s", [inv_id])
            conn.commit()
            raise Conflict("This workspace is no longer shared. The invitation was cancelled.")
        if accept:
            conn.execute(
                "INSERT INTO workspace_members (workspace_id, organization_id, user_id, role, added_by) VALUES (%s, %s, %s, %s, %s)",
                [inv["workspace_id"], actor.organization_id, actor.id, inv["role"], inv["invited_by"]],
            )
        status = "accepted" if accept else "declined"
        conn.execute("UPDATE invitations SET status = %s, responded_at = now(), responded_by = %s WHERE id = %s",
                     [status, actor.id, inv_id])
        _audit(conn, actor, f"invitation.{'accept' if accept else 'decline'}", inv["workspace_id"], "invitation", inv_id,
               {"role": inv["role"]})
    return {"id": inv_id, "workspace_id": inv["workspace_id"], "status": status, "role": inv["role"] if accept else None}


# ---- ownership transfer ----------------------------------------------------------------------------


def transfer_ownership(actor: Principal, workspace_id: str, new_owner_id: str, confirm_name: str | None) -> list[dict]:
    """Moves ownership to an existing, active member. The old owner becomes a workspace admin.

    Allowed for the current owner, or for the organization/department admin responsible for the workspace
    (recovery when the owner is gone). The new owner must already be a member, so an administrator cannot hand a
    workspace to themselves unless they were already invited into it.
    """
    with get_conn() as conn:
        ws = _load(conn, actor, workspace_id, lock=True)
        if not _is_privileged(ws):
            raise Forbidden("Only the workspace owner can transfer ownership.")
        if " ".join((confirm_name or "").split()) != ws["name"]:
            raise ValueError("Type the exact workspace name to confirm the transfer.")
        new_id = as_uuid(new_owner_id, "Member")
        if ws["role"] != "owner" and new_id == actor.id:
            raise Forbidden("An administrator cannot transfer a workspace to themselves.")
        target = conn.execute(
            """SELECT m.role, u.active, u.role AS account_role
               FROM workspace_members m JOIN users u ON u.id = m.user_id
               WHERE m.workspace_id = %s AND m.user_id = %s FOR UPDATE OF m""", [ws["id"], new_id],
        ).fetchone()
        if not target:
            raise Conflict("The new owner must already be a member of this workspace. Invite them first.")
        if target["role"] == "owner":
            raise Conflict("That person already owns this workspace.")
        if not target["active"]:
            raise Conflict("That account is deactivated.")
        if target["account_role"] == "viewer":
            raise Conflict("That account is read-only and cannot own a workspace.")
        old = conn.execute("SELECT user_id::text AS user_id FROM workspace_members WHERE workspace_id = %s AND role = 'owner' FOR UPDATE",
                           [ws["id"]]).fetchone()
        # order matters: a workspace may never have two owners, not even for a moment
        if old:
            conn.execute("UPDATE workspace_members SET role = 'admin' WHERE workspace_id = %s AND user_id = %s",
                         [ws["id"], old["user_id"]])
        conn.execute("UPDATE workspace_members SET role = 'owner' WHERE workspace_id = %s AND user_id = %s", [ws["id"], new_id])
        conn.execute("UPDATE workspaces SET updated_at = now() WHERE id = %s", [ws["id"]])
        _audit(conn, actor, "workspace.transfer_ownership", ws["id"], "user", new_id,
               {"from_user_id": old["user_id"] if old else None, "to_user_id": new_id,
                "previous_role": target["role"], "via": "owner" if ws["role"] == "owner" else "admin"})
    return list_members(actor, workspace_id)