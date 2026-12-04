from psycopg import sql
from psycopg.types.json import Jsonb

from app.core.db import get_conn
from app.repositories.scope import as_uuid, scope_sql


def create(conn, department_id, document_id, schema_name, table_name, title, columns, row_count, sample):
    conn.execute(
        """INSERT INTO datasets (organization_id, workspace_id, department_id, document_id, schema_name,
                                 table_name, title, columns, row_count, sample)
           SELECT d.organization_id, d.workspace_id, %s, d.id, %s, %s, %s, %s, %s, %s
             FROM documents d WHERE d.id = %s""",
        [department_id, schema_name, table_name, title, Jsonb(columns), row_count, Jsonb(sample), document_id],
    )


def drop_tables(conn, document_id):
    rows = conn.execute(
        "SELECT schema_name, table_name FROM datasets WHERE document_id = %s", [document_id]
    ).fetchall()
    for r in rows:
        conn.execute(
            sql.SQL("DROP TABLE IF EXISTS {}.{}").format(
                sql.Identifier(r["schema_name"]), sql.Identifier(r["table_name"])
            )
        )


def list_for_workspace(user, workspace_id, department_id, document_ids=None, limit=20):
    """The spreadsheet tables of ONE workspace that the user may read.

    The department id selects the database reader role, so only tables that live in that department's
    schema are returned.
    """
    where, params = scope_sql(user, "x")
    query = (
        "SELECT x.table_name, x.title, x.columns, x.row_count, x.sample FROM datasets x "
        f"WHERE {where} AND x.workspace_id = %s AND x.department_id = %s"
    )
    params += [workspace_id, department_id]
    if document_ids:
        query += " AND x.document_id = ANY(%s::uuid[])"
        params.append([as_uuid(i) for i in document_ids])
    query += " ORDER BY x.created_at DESC LIMIT %s"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    if document_ids and not rows:
        # the attached files are not spreadsheets, so use the workspace's spreadsheets instead
        return list_for_workspace(user, workspace_id, department_id, None, limit)
    return rows


def count_for_department(department_id):
    if not department_id:
        return 0
    with get_conn() as conn:
        return conn.execute(
            "SELECT count(*) AS n FROM datasets WHERE department_id = %s", [department_id]
        ).fetchone()["n"]