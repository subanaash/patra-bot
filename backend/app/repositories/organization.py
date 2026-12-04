from psycopg.types.json import Jsonb

from app.core.db import get_conn


def get(organization_id: str) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT name, description, rules, skills, tool_policies, record_templates FROM organizations WHERE id = %s",
            [organization_id],
        ).fetchone()
    if not row:
        raise LookupError("Organization not found.")
    return row


def update(organization_id: str, name, description, rules, skills, record_templates, tool_policies=None) -> None:
    """tool_policies=None leaves the saved policies as they are."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE organizations SET name = %s, description = %s, rules = %s, skills = %s,
                      record_templates = %s, tool_policies = COALESCE(%s, tool_policies), updated_at = now()
               WHERE id = %s""",
            [name, description, rules, Jsonb(skills) if skills is not None else None,
             Jsonb(record_templates), Jsonb(tool_policies) if tool_policies is not None else None, organization_id],
        )


def update(organization_id: str, name, description, rules, skills, record_templates) -> None:
    with get_conn() as conn:
        conn.execute(
            """UPDATE organizations SET name = %s, description = %s, rules = %s, skills = %s,
                      record_templates = %s, updated_at = now() WHERE id = %s""",
            [name, description, rules, Jsonb(skills) if skills is not None else None,
             Jsonb(record_templates), organization_id],
        )


def _slug(name: str) -> str:
    import re
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return base


def register(organization_name: str, owner_name: str, email: str) -> tuple[dict, str]:
    """Creates a new company and its first account (the organization owner). Returns (summary, api_key)."""
    import secrets

    from app.core.security import hash_key, new_api_key

    email = email.strip().lower()
    organization_name = " ".join(organization_name.split())
    owner_name = " ".join(owner_name.split())
    key = new_api_key()
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM users WHERE lower(email) = %s", [email]).fetchone():
            raise FileExistsError(f"{email} already has an account.")
        slug = _slug(organization_name)
        if conn.execute("SELECT 1 FROM organizations WHERE slug = %s", [slug]).fetchone():
            slug = f"{slug}-{secrets.token_hex(3)}"
        org_id = conn.execute(
            "INSERT INTO organizations (name, slug) VALUES (%s, %s) RETURNING id::text AS id", [organization_name, slug]
        ).fetchone()["id"]
        user_id = conn.execute(
            """INSERT INTO users (email, name, role, department_id, api_key_hash)
               VALUES (%s, %s, 'admin', NULL, %s) RETURNING id::text AS id""",
            [email, owner_name, hash_key(key)],
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO organization_members (organization_id, user_id, org_role) VALUES (%s, %s, 'owner')",
            [org_id, user_id],
        )
        conn.execute(
            """INSERT INTO audit_logs (organization_id, actor_id, action, target_type, target_id)
               VALUES (%s, %s, 'organization.register', 'organization', %s)""",
            [org_id, user_id, org_id],
        )
    return {"organization_id": org_id, "organization": organization_name, "slug": slug, "user_id": user_id}, key