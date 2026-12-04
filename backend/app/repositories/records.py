from psycopg.types.json import Jsonb

from app.core.db import get_conn
from app.repositories.scope import as_uuid, scope_sql


def save_table(document_id, department_id, record_type, table):
    """Stores one database row per table row. Extracting again replaces the old rows."""
    rows = [
        (document_id, department_id, record_type, Jsonb(dict(zip(table["columns"], row))), document_id)
        for row in table["rows"]
    ]
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM structured_records WHERE document_id = %s AND record_type = %s",
            [document_id, record_type],
        )
        if rows:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO structured_records (organization_id, workspace_id, document_id, department_id,
                                                      record_type, data)
                       SELECT d.organization_id, d.workspace_id, %s, %s, %s, %s
                         FROM documents d WHERE d.id = %s""",
                    rows,
                )


def list_records(user, record_type=None, document_id=None, limit=500):
    where, params = scope_sql(user, "r")
    sql = f"""SELECT r.id, r.document_id::text AS document_id, d.filename, r.record_type, r.data
              FROM structured_records r JOIN documents d ON d.id = r.document_id WHERE {where}"""
    if record_type:
        sql += " AND r.record_type = %s"
        params.append(record_type)
    if document_id:
        sql += " AND r.document_id = %s"
        params.append(as_uuid(document_id))
    sql += " ORDER BY r.id LIMIT %s"
    params.append(limit)
    with get_conn() as conn:
        return conn.execute(sql, params).fetchall()