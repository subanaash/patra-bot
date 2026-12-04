"""Command-line administration.

  python -m app.scripts.manage create-organization --name "Acme" --owner-email a@acme.com --owner-name "Ada"
  python -m app.scripts.manage create-department --org acme HR
  python -m app.scripts.manage create-user --org acme --email b@acme.com --name Bo --role member --department HR
  python -m app.scripts.manage list-users
  python -m app.scripts.manage list-quarantine
  python -m app.scripts.manage resolve-workspace --workspace-id <uuid> --department HR --owner-email b@acme.com

--org is the organization slug; it can be left out when only one organization exists.
"""
import argparse

from app.core.db import get_conn, init_db, pool
from app.core.security import ORG_ROLES, PERMISSIONS, hash_key, new_api_key


def _org(conn, slug: str | None) -> dict:
    if slug:
        row = conn.execute("SELECT id::text AS id, name, slug FROM organizations WHERE slug = %s", [slug]).fetchone()
        if not row:
            raise SystemExit(f"Organization not found: {slug}")
        return row
    rows = conn.execute("SELECT id::text AS id, name, slug FROM organizations").fetchall()
    if len(rows) != 1:
        raise SystemExit("There is more than one organization (or none). Add --org <slug>.")
    return rows[0]


def _department(conn, org_id: str, name: str) -> str:
    row = conn.execute(
        "SELECT id::text AS id FROM departments WHERE organization_id = %s AND lower(name) = lower(%s)", [org_id, name]
    ).fetchone()
    if not row:
        raise SystemExit(f"Department not found: {name}")
    return row["id"]


def main() -> None:
    parser = argparse.ArgumentParser(prog="manage")
    sub = parser.add_subparsers(dest="cmd", required=True)

    o = sub.add_parser("create-organization")
    o.add_argument("--name", required=True)
    o.add_argument("--owner-email", required=True)
    o.add_argument("--owner-name", required=True)

    dept = sub.add_parser("create-department")
    dept.add_argument("name")
    dept.add_argument("--org")

    user = sub.add_parser("create-user")
    user.add_argument("--org")
    user.add_argument("--email", required=True)
    user.add_argument("--name", required=True)
    user.add_argument("--role", required=True, choices=sorted(PERMISSIONS))
    user.add_argument("--org-role", choices=[r for r in ORG_ROLES if r != "owner"])
    user.add_argument("--department")

    lu = sub.add_parser("list-users")
    lu.add_argument("--org")

    sub.add_parser("list-quarantine")

    rw = sub.add_parser("resolve-workspace")
    rw.add_argument("--workspace-id", required=True)
    rw.add_argument("--department", required=True)
    rw.add_argument("--owner-email", required=True)

    args = parser.parse_args()
    init_db()
    pool.open(wait=True)
    try:
        if args.cmd == "create-organization":
            from app.repositories import organization as organization_repo

            try:
                summary, key = organization_repo.register(args.name, args.owner_name, args.owner_email)
            except FileExistsError as error:
                raise SystemExit(str(error))
            print(f"Created organization {summary['organization']} (slug: {summary['slug']})")
            print(f"OWNER API KEY (shown only once, save it now): {key}")
            return

        with get_conn() as conn:
            if args.cmd == "create-department":
                org = _org(conn, args.org)
                conn.execute(
                    "INSERT INTO departments (organization_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    [org["id"], args.name],
                )
                print(f"Department ready in {org['name']}: {args.name}")

            elif args.cmd == "create-user":
                org = _org(conn, args.org)
                dept_id = _department(conn, org["id"], args.department) if args.department else None
                org_role = args.org_role or ("admin" if args.role == "admin" else "member")
                if org_role in ("member", "dept_admin") and not dept_id:
                    raise SystemExit("Only organization admins can be created without a department.")
                key = new_api_key()
                user_id = conn.execute(
                    """INSERT INTO users (email, name, role, department_id, api_key_hash)
                       VALUES (%s, %s, %s, %s, %s) RETURNING id""",
                    [args.email.strip().lower(), args.name, args.role, dept_id, hash_key(key)],
                ).fetchone()["id"]
                conn.execute(
                    "INSERT INTO organization_members (organization_id, user_id, org_role, department_id) VALUES (%s, %s, %s, %s)",
                    [org["id"], user_id, org_role, dept_id],
                )
                print(f"Created {args.role} ({org_role}) {args.email} in {org['name']}")
                print(f"API KEY (shown only once, save it now): {key}")

            elif args.cmd == "list-users":
                org = _org(conn, args.org)
                for r in conn.execute(
                    """SELECT u.email, u.role, m.org_role, d.name AS department FROM users u
                       JOIN organization_members m ON m.user_id = u.id AND m.organization_id = %s
                       LEFT JOIN departments d ON d.id = m.department_id ORDER BY u.email""",
                    [org["id"]],
                ).fetchall():
                    print(r["email"], r["role"], r["org_role"], r["department"] or "-")

            elif args.cmd == "list-quarantine":
                rows = conn.execute(
                    """SELECT q.kind, q.workspace_id::text AS workspace_id, w.name, d.name AS department, q.reason
                       FROM migration_quarantine q
                       LEFT JOIN workspaces w ON w.id = q.workspace_id
                       LEFT JOIN departments d ON d.id = w.department_id
                       WHERE q.resolved_at IS NULL ORDER BY q.id"""
                ).fetchall()
                if not rows:
                    print("Nothing to resolve.")
                for r in rows:
                    print(f"[{r['kind']}] {r['workspace_id'] or '-'} | {r['name'] or '-'} | {r['department'] or 'no department'} | {r['reason']}")

            elif args.cmd == "resolve-workspace":
                ws = conn.execute(
                    "SELECT id::text AS id, organization_id::text AS organization_id, status FROM workspaces WHERE id = %s",
                    [args.workspace_id],
                ).fetchone()
                if not ws or ws["status"] != "quarantined":
                    raise SystemExit("That workspace was not found or is not quarantined.")
                dept_id = _department(conn, ws["organization_id"], args.department)
                owner = conn.execute(
                    """SELECT u.id FROM users u JOIN organization_members m ON m.user_id = u.id
                       WHERE lower(u.email) = lower(%s) AND m.organization_id = %s""",
                    [args.owner_email, ws["organization_id"]],
                ).fetchone()
                if not owner:
                    raise SystemExit("The owner must be a member of the same organization.")
                conn.execute(
                    "UPDATE workspaces SET department_id = %s, status = 'active', created_by = COALESCE(created_by, %s), updated_at = now() WHERE id = %s",
                    [dept_id, owner["id"], ws["id"]],
                )
                conn.execute(
                    """INSERT INTO workspace_members (workspace_id, organization_id, user_id, role, added_by)
                       VALUES (%s, %s, %s, 'owner', %s) ON CONFLICT (workspace_id, user_id) DO UPDATE SET role = 'owner'""",
                    [ws["id"], ws["organization_id"], owner["id"], owner["id"]],
                )
                conn.execute(
                    "UPDATE migration_quarantine SET resolved_at = now(), resolution = %s WHERE workspace_id = %s AND resolved_at IS NULL",
                    [f"Assigned to {args.department}, owner {args.owner_email}", ws["id"]],
                )
                conn.execute(
                    """INSERT INTO audit_logs (organization_id, workspace_id, action, target_type, target_id, detail)
                       VALUES (%s, %s, 'workspace.quarantine_resolved', 'workspace', %s, %s::jsonb)""",
                    [ws["organization_id"], ws["id"], ws["id"],
                     '{"owner": "%s", "department": "%s"}' % (args.owner_email, args.department)],
                )
                print("Workspace resolved and active.")
    finally:
        pool.close()


if __name__ == "__main__":
    main()