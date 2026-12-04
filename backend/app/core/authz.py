"""The one place that decides who may do what.

Three levels, always checked in this order:
  1. Organization: the signed-in user's organization comes from the database (Principal), never from the request.
  2. Department: only used for people management (department admins) and to describe a workspace.
  3. Workspace: a person reaches a workspace's data ONLY through a row in workspace_members.
     Department membership and organization admin roles do NOT open a workspace.

A workspace the person cannot use is reported as "not found" (404), the same as one that does not exist,
so the API never confirms that someone else's workspace is there.
"""
import logging
import uuid
from dataclasses import dataclass

from fastapi import HTTPException

from app.core import audit as audit_log
from app.core.db import get_conn
from app.core.security import Principal

logger = logging.getLogger(__name__)

# What each WORKSPACE role may do inside that workspace.
WORKSPACE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset({
        "read", "chat", "upload", "extract", "delete_document_any", "manage_conversations_any",
        "manage_members", "manage_settings", "delete_workspace",
    }),
    "admin": frozenset({
        "read", "chat", "upload", "extract", "delete_document_any", "manage_conversations_any",
        "manage_members", "manage_settings",
    }),
    "member": frozenset({"read", "chat", "upload", "extract"}),
    "viewer": frozenset({"read"}),
}

# A workspace permission that also needs the matching ACCOUNT permission (see security.PERMISSIONS),
# so a read-only account stays read-only everywhere.
_NEEDS_ACCOUNT_PERMISSION = {"upload": "upload", "extract": "extract"}

ASSIGNABLE_ROLES = ("admin", "member", "viewer")   # 'owner' is set at creation and by explicit transfer only


class NotFound(LookupError):
    """Also used for 'not allowed to know about it'. Maps to HTTP 404."""


class Forbidden(PermissionError):
    """The workspace is visible to the person but their role lacks this permission. Maps to HTTP 403."""


@dataclass(frozen=True)
class WorkspaceAccess:
    workspace_id: str
    organization_id: str
    department_id: str | None
    role: str
    name: str

    def can(self, permission: str) -> bool:
        return permission in WORKSPACE_PERMISSIONS.get(self.role, frozenset())


def as_uuid(value, what: str = "Resource") -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise NotFound(f"{what} not found.")


def get_workspace_access(user: Principal, workspace_id) -> WorkspaceAccess:
    """Returns the user's access to a workspace, or raises NotFound.

    One query checks all at once: the workspace exists, is in the user's organization, is not quarantined,
    and the user has a membership row. Nothing from the request is trusted except the workspace id itself,
    and that id is only ever matched against the database.
    """
    ws_id = as_uuid(workspace_id, "Workspace")
    with get_conn() as conn:
        row = conn.execute(
            """SELECT w.id::text AS workspace_id, w.organization_id::text AS organization_id,
                      w.department_id::text AS department_id, w.name, m.role
               FROM workspaces w
               JOIN workspace_members m ON m.workspace_id = w.id AND m.user_id = %s
               WHERE w.id = %s AND w.organization_id = %s AND w.status = 'active'""",
            [user.id, ws_id, user.organization_id],
        ).fetchone()
    if not row:
        raise NotFound("Workspace not found.")
    return WorkspaceAccess(**row)


def require_workspace(user: Principal, workspace_id, permission: str = "read") -> WorkspaceAccess:
    """Use this at the start of every endpoint, tool and background job that touches workspace data."""
    access = get_workspace_access(user, workspace_id)
    if not access.can(permission):
        raise Forbidden("Your role in this workspace does not allow this.")
    account_permission = _NEEDS_ACCOUNT_PERMISSION.get(permission)
    if account_permission and not user.can(account_permission):
        raise Forbidden("Your account role does not allow this.")
    return access


def list_my_workspaces(user: Principal) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(
            """SELECT w.id::text AS id, w.name, w.description, w.department_id::text AS department_id,
                      d.name AS department, m.role,
                      (SELECT count(*) FROM workspace_members x WHERE x.workspace_id = w.id) AS member_count
               FROM workspaces w
               JOIN workspace_members m ON m.workspace_id = w.id AND m.user_id = %s
               LEFT JOIN departments d ON d.id = w.department_id
               WHERE w.organization_id = %s AND w.status = 'active'
               ORDER BY w.created_at, w.id""",
            [user.id, user.organization_id],
        ).fetchall()


# ---- organization and department checks -------------------------------------------------------


def require_org_admin(user: Principal) -> None:
    if not user.is_admin:
        raise Forbidden("Only organization admins can do this.")


def require_department_in_org(user: Principal, department_id) -> str:
    """A department id from a request is valid only if it belongs to the user's own organization."""
    dept_id = as_uuid(department_id, "Department")
    with get_conn() as conn:
        ok = conn.execute(
            "SELECT 1 FROM departments WHERE id = %s AND organization_id = %s", [dept_id, user.organization_id]
        ).fetchone()
    if not ok:
        raise NotFound("Department not found.")
    return dept_id


def require_user_in_org(user: Principal, user_id) -> str:
    uid = as_uuid(user_id, "User")
    with get_conn() as conn:
        ok = conn.execute(
            "SELECT 1 FROM organization_members WHERE user_id = %s AND organization_id = %s", [uid, user.organization_id]
        ).fetchone()
    if not ok:
        raise NotFound("User not found.")
    return uid


# ---- audit trail ----------------------------------------------------------------------------


def audit(user: Principal | None, action: str, workspace_id=None, target_type: str | None = None,
          target_id=None, detail: dict | None = None, organization_id: str | None = None,
          outcome: str = "success") -> None:
    """Writes one audit row (request id and IP are added automatically). A failure to log never breaks the request."""
    audit_log.record(user, action, workspace_id, target_type, target_id, detail, organization_id, outcome)


# ---- HTTP translation --------------------------------------------------------------------


def http_error(exc: Exception) -> HTTPException:
    """NotFound -> 404, Forbidden -> 403. Use in every endpoint's except block."""
    if isinstance(exc, NotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, Forbidden):
        return HTTPException(status_code=403, detail=str(exc))
    raise exc