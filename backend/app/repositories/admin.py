import re
import uuid

import psycopg.errors
from psycopg import sql

from app.core.authz import audit
from app.core.db import dept_reader, dept_schema, get_conn
from app.core.security import PERMISSIONS, Principal, hash_key, new_api_key


class Conflict(Exception):
    """The request is valid but clashes with existing data (maps to HTTP 409)."""


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ASSIGNABLE_ORG_ROLES = ("admin", "dept_admin", "member")   # 'owner' is created at registration only

# Every user query is limited to ONE organization: the caller's. The id never comes from the request.
_USER_SELECT = """SELECT u.id::text AS id, u.email, u.name, u.role, u.active, m.org_role,
                         m.department_id::text AS department_id, d.name AS department,
                         (extract(epoch FROM u.created_at) * 1000)::bigint AS created_at
                  FROM users u
                  JOIN organization_members m ON m.user_id = u.id AND m.organization_id = %s
                  LEFT JOIN departments d ON d.id = m.department_id"""


def _uuid(value, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise LookupError(f"{what} not found.")


def roles() -> dict:
    return {role: sorted(perms) for role, perms in PERMISSIONS.items()}


# ---- departments ---------------------------------------------------------------


def list_departments(actor: Principal) -> list[dict]:
    where, params = "", [actor.organization_id]
    if not actor.is_admin:   # a department admin only sees their own department
        where, params = " AND d.id = %s", [actor.organization_id, actor.department_id]
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT d.id::text AS id, d.name,
                      (SELECT count(*) FROM organization_members m WHERE m.department_id = d.id) AS user_count,
                      (SELECT count(*) FROM documents x WHERE x.department_id = d.id) AS document_count,
                      (SELECT count(*) FROM workspaces w WHERE w.department_id = d.id) AS workspace_count
               FROM departments d WHERE d.organization_id = %s{where} ORDER BY lower(d.name)""",
            params,
        ).fetchall()


def _clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Department name is required.")
    return name


def create_department(actor: Principal, name: str) -> dict:
    name = _clean_name(name)
    with get_conn() as conn:
        if conn.execute(
            "SELECT 1 FROM departments WHERE organization_id = %s AND lower(name) = lower(%s)",
            [actor.organization_id, name],
        ).fetchone():
            raise Conflict(f"A department named '{name}' already exists.")
        row = conn.execute(
            "INSERT INTO departments (organization_id, name) VALUES (%s, %s) RETURNING id::text AS id, name",
            [actor.organization_id, name],
        ).fetchone()
    audit(actor, "department.create", target_type="department", target_id=row["id"], detail={"name": name})
    return {**row, "user_count": 0, "document_count": 0, "workspace_count": 0}


def rename_department(actor: Principal, department_id: str, name: str) -> dict:
    dept_id = _uuid(department_id, "Department")
    name = _clean_name(name)
    with get_conn() as conn:
        if conn.execute(
            "SELECT 1 FROM departments WHERE organization_id = %s AND lower(name) = lower(%s) AND id <> %s",
            [actor.organization_id, name, dept_id],
        ).fetchone():
            raise Conflict(f"A department named '{name}' already exists.")
        row = conn.execute(
            "UPDATE departments SET name = %s WHERE id = %s AND organization_id = %s RETURNING id::text AS id, name",
            [name, dept_id, actor.organization_id],
        ).fetchone()
    if not row:
        raise LookupError("Department not found.")
    audit(actor, "department.rename", target_type="department", target_id=dept_id, detail={"name": name})
    return row


def delete_department(actor: Principal, department_id: str) -> None:
    """Only an empty department can be deleted, so no workspaces, documents or accounts are lost by accident."""
    dept_id = _uuid(department_id, "Department")
    with get_conn() as conn:
        if not conn.execute(
            "SELECT 1 FROM departments WHERE id = %s AND organization_id = %s", [dept_id, actor.organization_id]
        ).fetchone():
            raise LookupError("Department not found.")
        users = conn.execute("SELECT count(*) AS n FROM organization_members WHERE department_id = %s", [dept_id]).fetchone()["n"]
        workspaces = conn.execute("SELECT count(*) AS n FROM workspaces WHERE department_id = %s", [dept_id]).fetchone()["n"]
        if users or workspaces:
            raise Conflict(
                f"This department still has {users} user(s) and {workspaces} workspace(s). Move or delete them first."
            )
        try:
            conn.execute("DELETE FROM departments WHERE id = %s AND organization_id = %s", [dept_id, actor.organization_id])
        except psycopg.errors.ForeignKeyViolation:
            raise Conflict("This department still has saved data, so it cannot be deleted.")

        # remove the department's private schema and its read-only database user
        schema = dept_schema(dept_id)
        role, _ = dept_reader(dept_id)
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role]).fetchone():
            conn.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
    audit(actor, "department.delete", target_type="department", target_id=dept_id)


# ---- users and API keys --------------------------------------------------------


def list_users(actor: Principal) -> list[dict]:
    query, params = _USER_SELECT, [actor.organization_id]
    if not actor.is_admin:
        query += " WHERE m.department_id = %s"
        params.append(actor.department_id)
    with get_conn() as conn:
        return conn.execute(query + " ORDER BY u.active DESC, lower(u.email)", params).fetchall()


def _get_user(conn, actor: Principal, user_id: str) -> dict:
    row = conn.execute(_USER_SELECT + " WHERE u.id = %s", [actor.organization_id, user_id]).fetchone()
    if not row:
        raise LookupError("User not found.")   # also what a user of ANOTHER organization looks like
    return row


def _assert_can_manage(actor: Principal, target: dict) -> None:
    """Who may change this account. A department admin only manages ordinary members of their own department."""
    if actor.is_admin:
        if target["org_role"] == "owner" and actor.org_role != "owner":
            raise PermissionError("Only the organization owner can change the owner.")
        return
    if not (actor.is_dept_admin and target["department_id"] == actor.department_id and target["org_role"] == "member"):
        raise LookupError("User not found.")


def _check_new_values(conn, actor: Principal, role: str, org_role: str, department_id: str | None) -> str | None:
    if role not in PERMISSIONS:
        raise ValueError(f"Unknown role: {role}")
    if org_role not in _ASSIGNABLE_ORG_ROLES:
        raise ValueError(f"Unknown organization role: {org_role}")
    if not actor.is_admin:
        # a department admin can only add ordinary members to their own department
        if org_role != "member" or role == "admin":
            raise PermissionError("Department admins can only add ordinary members.")
        department_id = actor.department_id
    if department_id:
        department_id = _uuid(department_id, "Department")
        if not conn.execute(
            "SELECT 1 FROM departments WHERE id = %s AND organization_id = %s", [department_id, actor.organization_id]
        ).fetchone():
            raise LookupError("Department not found.")
        if not actor.manages_department(department_id):
            raise LookupError("Department not found.")
    elif org_role in ("member", "dept_admin"):
        raise ValueError("Only organization admins can be created without a department.")
    if role == "admin" and not actor.is_admin:
        raise PermissionError("Only organization admins can create admin accounts.")
    return department_id


def create_user(actor: Principal, email: str, name: str, role: str, department_id: str | None,
                org_role: str | None = None) -> tuple[dict, str]:
    email, name = email.strip().lower(), " ".join(name.split())
    if not _EMAIL.match(email):
        raise ValueError("Enter a valid email address.")
    if not name:
        raise ValueError("Name is required.")
    org_role = org_role or ("admin" if role == "admin" else "member")
    key = new_api_key()
    with get_conn() as conn:
        department_id = _check_new_values(conn, actor, role, org_role, department_id)
        if conn.execute("SELECT 1 FROM users WHERE lower(email) = %s", [email]).fetchone():
            raise Conflict(f"{email} already has an account.")
        user_id = conn.execute(
            """INSERT INTO users (email, name, role, department_id, api_key_hash)
               VALUES (%s, %s, %s, %s, %s) RETURNING id::text AS id""",
            [email, name, role, department_id, hash_key(key)],
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO organization_members (organization_id, user_id, org_role, department_id)
               VALUES (%s, %s, %s, %s)""",
            [actor.organization_id, user_id, org_role, department_id],
        )
        user = _get_user(conn, actor, user_id)
    audit(actor, "user.create", target_type="user", target_id=user_id, detail={"org_role": org_role, "role": role})
    return user, key


def _owner_count(conn, actor: Principal) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM organization_members m JOIN users u ON u.id = m.user_id "
        "WHERE m.organization_id = %s AND m.org_role = 'owner' AND u.active",
        [actor.organization_id],
    ).fetchone()["n"]


def update_user(actor: Principal, user_id: str, changes: dict) -> dict:
    """changes holds only the fields to change: name, role, org_role, department_id, active."""
    user_id = _uuid(user_id, "User")
    with get_conn() as conn:
        current = _get_user(conn, actor, user_id)
        _assert_can_manage(actor, current)
        if user_id == actor.id:
            # an admin can never lock themselves (and so possibly everyone) out
            if changes.get("org_role", current["org_role"]) != current["org_role"] or changes.get("active", current["active"]) is False:
                raise Conflict("You cannot demote or deactivate your own account. Ask another admin.")
        if current["org_role"] == "owner" and (
            changes.get("active") is False or changes.get("org_role", "owner") != "owner"
        ) and _owner_count(conn, actor) <= 1:
            raise Conflict("The organization needs at least one active owner.")

        role = changes.get("role", current["role"])
        org_role = changes.get("org_role", current["org_role"])
        department_id = changes["department_id"] if "department_id" in changes else current["department_id"]
        if org_role == "owner" and current["org_role"] != "owner":
            raise ValueError("The owner role cannot be given through this API.")
        if current["org_role"] == "owner" and org_role == "owner":
            # an unchanged owner may have no department; the values are still checked
            if role not in PERMISSIONS:
                raise ValueError(f"Unknown role: {role}")
            if department_id:
                department_id = _uuid(department_id, "Department")
                if not conn.execute("SELECT 1 FROM departments WHERE id = %s AND organization_id = %s",
                                    [department_id, actor.organization_id]).fetchone():
                    raise LookupError("Department not found.")
        else:
            department_id = _check_new_values(conn, actor, role, org_role, department_id)

        name = " ".join(changes["name"].split()) if "name" in changes else current["name"]
        if not name:
            raise ValueError("Name is required.")
        active = changes.get("active", current["active"])
        conn.execute(
            "UPDATE users SET name = %s, role = %s, department_id = %s, active = %s WHERE id = %s",
            [name, role, department_id, active, user_id],
        )
        conn.execute(
            "UPDATE organization_members SET org_role = %s, department_id = %s WHERE organization_id = %s AND user_id = %s",
            [org_role, department_id, actor.organization_id, user_id],
        )
        user = _get_user(conn, actor, user_id)
    audit(actor, "user.update", target_type="user", target_id=user_id, detail={k: v for k, v in changes.items()})
    return user


def rotate_key(actor: Principal, user_id: str) -> tuple[dict, str]:
    """Issues a new key. The old one stops working immediately."""
    user_id = _uuid(user_id, "User")
    key = new_api_key()
    with get_conn() as conn:
        _assert_can_manage(actor, _get_user(conn, actor, user_id))
        conn.execute("UPDATE users SET api_key_hash = %s WHERE id = %s", [hash_key(key), user_id])
        user = _get_user(conn, actor, user_id)
    audit(actor, "user.rotate_key", target_type="user", target_id=user_id)
    return user, key


def delete_user(actor: Principal, user_id: str) -> None:
    user_id = _uuid(user_id, "User")
    if user_id == actor.id:
        raise Conflict("You cannot delete your own account.")
    with get_conn() as conn:
        target = _get_user(conn, actor, user_id)
        _assert_can_manage(actor, target)
        if target["org_role"] == "owner" and _owner_count(conn, actor) <= 1:
            raise Conflict("The organization needs at least one active owner.")
        sole = conn.execute(
            """SELECT count(*) AS n FROM workspace_members m
               WHERE m.user_id = %s AND m.role = 'owner'
                 AND NOT EXISTS (SELECT 1 FROM workspace_members o
                                 WHERE o.workspace_id = m.workspace_id AND o.role = 'owner' AND o.user_id <> m.user_id)""",
            [user_id],
        ).fetchone()["n"]
        if sole:
            raise Conflict(f"This user is the only owner of {sole} workspace(s). Transfer ownership first, or deactivate the account.")
        try:
            conn.execute("DELETE FROM users WHERE id = %s", [user_id])
        except psycopg.errors.ForeignKeyViolation:
            raise Conflict("This user owns documents or history. Deactivate the account instead.")
    audit(actor, "user.delete", target_type="user", target_id=user_id)