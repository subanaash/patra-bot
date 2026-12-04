from pgvector import Vector

from app.core import authz
from app.core.db import get_conn
from app.repositories import datasets as datasets_repo
from app.repositories.scope import as_uuid, scope_sql


def create_document(owner_id, department_id, workspace_id, filename, file_type, size, status, full_text, chunks):
    """chunks is a list of (page, text, vector). The document and all its chunks save together.

    The caller must already have checked the user's access to the workspace (ingest_service does).
    The organization is always taken from the workspace, never from the request.
    """
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO documents (organization_id, department_id, workspace_id, owner_id, filename, file_type,
                                      size_bytes, status, full_text, chunk_count)
               VALUES ((SELECT organization_id FROM workspaces WHERE id = %s),
                       %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id::text AS id, organization_id::text AS organization_id""",
            [workspace_id, department_id, workspace_id, owner_id, filename, file_type, size, status, full_text,
             len(chunks)],
        ).fetchone()
        doc_id, organization_id = row["id"], row["organization_id"]
        if chunks:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO chunks (document_id, organization_id, department_id, workspace_id, page, content, embedding)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    [(doc_id, organization_id, department_id, workspace_id, page, text, Vector(vec))
                     for page, text, vec in chunks],
                )
    return doc_id


def list_documents(user, workspace_id=None):
    where, params = scope_sql(user)
    sql = f"""SELECT id::text AS document_id, workspace_id, filename, file_type, status,
                     size_bytes AS size, length(full_text) AS character_count,
                     (extract(epoch FROM created_at) * 1000)::bigint AS uploaded_at
              FROM documents d WHERE {where}"""
    if workspace_id:
        sql += " AND d.workspace_id = %s"
        params.append(authz.as_uuid(workspace_id, "Workspace"))
    sql += " ORDER BY created_at DESC"
    with get_conn() as conn:
        return conn.execute(sql, params).fetchall()


def get_document(user, document_id):
    doc_id = as_uuid(document_id)
    where, params = scope_sql(user)
    with get_conn() as conn:
        row = conn.execute(
            f"""SELECT d.id::text AS id, d.department_id::text AS department_id,
                       d.workspace_id::text AS workspace_id,
                       d.owner_id::text AS owner_id, d.filename, d.full_text, d.status
                FROM documents d WHERE d.id = %s AND {where}""",
            [doc_id, *params],
        ).fetchone()
    if not row:
        raise LookupError("Document not found.")
    return row


def count_indexed(user, workspace_id):
    where, params = scope_sql(user)
    with get_conn() as conn:
        return conn.execute(
            f"SELECT count(*) AS n FROM documents d WHERE {where} AND d.workspace_id = %s AND d.status = 'indexed'",
            [*params, authz.as_uuid(workspace_id, "Workspace")],
        ).fetchone()["n"]


def delete_document(document_id):
    doc_id = as_uuid(document_id)
    with get_conn() as conn:
        datasets_repo.drop_tables(conn, doc_id)
        conn.execute("DELETE FROM uploaded_images WHERE document_id = %s", [doc_id])
        conn.execute("DELETE FROM documents WHERE id = %s", [doc_id])


def search_chunks(user, vector, workspace_id, document_ids, k):
    where, params = scope_sql(user, "c")
    sql = f"""SELECT c.id AS chunk_id, c.content AS text, c.page, c.document_id::text AS document_id, d.filename,
                     1 - (c.embedding <=> %s) AS score
              FROM chunks c JOIN documents d ON d.id = c.document_id
              WHERE {where}"""
    args = [Vector(vector), *params]
    if workspace_id:
        sql += " AND c.workspace_id = %s"
        args.append(authz.as_uuid(workspace_id, "Workspace"))
    if document_ids:
        sql += " AND c.document_id = ANY(%s::uuid[])"
        args.append([as_uuid(i) for i in document_ids])
    sql += " ORDER BY c.embedding <=> %s LIMIT %s"
    args += [Vector(vector), k]
    with get_conn() as conn:
        # without this, a workspace filter can make the vector index return too few rows
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        rows = conn.execute(sql, args).fetchall()
    for r in rows:
        r["score"] = round(float(r["score"]), 3)
    return rows


def get_passage(user, document_id, chunk_id, around=700):
    """A cited chunk with the text around it, so the user can verify it in context."""
    doc_id = as_uuid(document_id)
    where, params = scope_sql(user, "d")   # same workspace rule as everything else
    with get_conn() as conn:
        row = conn.execute(
            f"""SELECT c.content, c.page, d.filename, d.full_text
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE c.id = %s AND c.document_id = %s AND {where}""",
            [chunk_id, doc_id, *params],
        ).fetchone()
    if not row:
        raise LookupError("Source not found.")
    content, full = row["content"], row["full_text"] or ""
    i = full.find(content)
    result = {"document_id": doc_id, "filename": row["filename"], "page": row["page"] or None}
    if i < 0:  # chunk text was normalised by the splitter: show the passage alone
        return {**result, "before": "", "match": content, "after": "", "cut_before": False, "cut_after": False}
    j = i + len(content)
    return {
        **result,
        "before": full[max(0, i - around):i],
        "match": content,
        "after": full[j:j + around],
        "cut_before": i > around,
        "cut_after": len(full) > j + around,
    }