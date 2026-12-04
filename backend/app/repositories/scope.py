import uuid


def scope_sql(user, alias: str = "d"):
    """The one data-access rule. Every query that reads workspace data must use it.

    A row is visible only when BOTH are true:
      1. it belongs to the signed-in user's organization, and
      2. its workspace is active and the user has a row in workspace_members for it.

    Organization admin roles and departments do NOT open a workspace (see core/authz.py).
    The alias must point at a table that has organization_id and workspace_id columns.
    Returns (sql_text, params). The params must be placed in the query in the same order as the text.
    """
    return (
        f"({alias}.organization_id = %s AND {alias}.workspace_id IN ("
        "SELECT m.workspace_id FROM workspace_members m "
        "JOIN workspaces w ON w.id = m.workspace_id "
        "WHERE m.user_id = %s AND w.organization_id = %s AND w.status = 'active'))",
        [user.organization_id, user.id, user.organization_id],
    )


def as_uuid(value) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise LookupError("Document not found.")