import hashlib
import secrets
from dataclasses import dataclass
from starlette.concurrency import run_in_threadpool
from fastapi import Depends, Header, HTTPException
from app.core import audit, request_context
from app.core.db import get_conn

# What each account role may do. The ORGANIZATION role (owner / admin / dept_admin / member) is separate:
# it controls who manages people and departments, and never gives access to a workspace's data.
PERMISSIONS = {
    "admin": {"read", "upload", "extract", "delete_any", "schedule"},
    "manager": {"read", "upload", "extract", "delete_any", "schedule"},
    "member": {"read", "upload", "extract", "delete_own", "schedule"},
    "viewer": {"read"},
}

ORG_ROLES = ("owner", "admin", "dept_admin", "member")


@dataclass(frozen=True)
class Principal:
    id: str
    email: str
    name: str
    role: str
    organization_id: str
    org_role: str
    department_id: str | None
    department_name: str | None = None
    language: str | None = None
    organization_name: str | None = None

    @property
    def is_admin(self) -> bool:
        """Organization owner or admin: manages people, departments and the organization profile."""
        return self.org_role in ("owner", "admin")

    @property
    def is_dept_admin(self) -> bool:
        return self.org_role == "dept_admin"

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS.get(self.role, set())

    def manages_department(self, department_id: str | None) -> bool:
        """True for organization admins (any department) and for a department admin (their own)."""
        if self.is_admin:
            return True
        return self.is_dept_admin and department_id is not None and str(department_id) == str(self.department_id)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_api_key() -> str:
    return "patra_" + secrets.token_urlsafe(32)


_USER_SQL = """SELECT u.id::text AS id, u.email, u.name, u.role, u.language,
                      m.organization_id::text AS organization_id, m.org_role,
                      m.department_id::text AS department_id, d.name AS department_name,
                      o.name AS organization_name
               FROM users u
               JOIN organization_members m ON m.user_id = u.id
               JOIN organizations o ON o.id = m.organization_id
               LEFT JOIN departments d ON d.id = m.department_id
               WHERE {where} AND u.active"""


def _find_user(key_hash: str):
    # The organization and department come from organization_members, never from anything the client sends.
    with get_conn() as conn:
        return conn.execute(_USER_SQL.format(where="u.api_key_hash = %s"), [key_hash]).fetchone()


def principal_by_id(user_id: str) -> "Principal | None":
    """Loads an active user without an API key. Used by the scheduler, which runs a task as its owner."""
    with get_conn() as conn:
        row = conn.execute(_USER_SQL.format(where="u.id = %s"), [user_id]).fetchone()
    return Principal(**row) if row else None


async def current_user(authorization: str = Header(default="")) -> Principal:
    scheme, _, key = authorization.partition(" ")
    if scheme.lower() != "bearer" or not key.strip():
        raise HTTPException(status_code=401, detail="Missing API key.")
    row = await run_in_threadpool(_find_user, hash_key(key.strip()))
    if not row:
        await _failed_sign_in("invalid_key")
        raise HTTPException(status_code=401, detail="Invalid API key.")
    return Principal(**row)


async def _failed_sign_in(reason: str) -> None:
    """Audit a rejected key (at most one row per IP per 30 seconds; the key itself is never stored)."""
    ip = request_context.client_ip_var.get() or "unknown"
    await run_in_threadpool(audit.security_event, "auth.failed", {"reason": reason, "ip": ip}, None, ip, 30.0)


async def admin_user(user: Principal = Depends(current_user)) -> Principal:
    if not user.is_admin:
        await run_in_threadpool(
            audit.security_event, "auth.forbidden", {"required": "org admin"}, user, "", 30.0
        )
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


async def people_manager(user: Principal = Depends(current_user)) -> Principal:
    """Organization admins and department admins (the second kind only for their own department)."""
    if not (user.is_admin or user.is_dept_admin):
        await run_in_threadpool(
            audit.security_event, "auth.forbidden", {"required": "people manager"}, user, "", 30.0
        )
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


async def user_from_key(key: str) -> Principal | None:
    row = await run_in_threadpool(_find_user, hash_key(key.strip()))
    if not row:
        await _failed_sign_in("invalid_key_mcp")
    return Principal(**row) if row else None