from app.core import authz
from app.core.db import get_conn
from app.repositories.scope import as_uuid, scope_sql

UPLOAD_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def save_image(user, run_id, prompt, mime, data, workspace_id=None) -> str:
    """A picture the assistant created. The user must be allowed to chat in the workspace."""
    access = authz.require_workspace(user, workspace_id, "chat")
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO generated_images (organization_id, department_id, workspace_id, created_by, run_id, prompt, mime, data)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
            [access.organization_id, access.department_id, access.workspace_id, user.id, run_id, prompt[:2000], mime, data],
        ).fetchone()["id"]


def save_upload(user, department_id, workspace_id, document_id, filename, mime, data) -> str:
    """The original of an image a user attached in chat (kept so it shows in the Images library).
    The caller (ingest_service) has already checked the user's access to the workspace."""
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO uploaded_images (organization_id, department_id, workspace_id, created_by, document_id, filename, mime, data)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
            [user.organization_id, department_id, workspace_id, user.id, document_id, filename[:300], mime, data],
        ).fetchone()["id"]


def list_images(user, workspace_id=None) -> list[dict]:
    """Metadata only (no bytes), newest first: generated + uploaded images the user may see.
    With a workspace id only that workspace is listed (and the user must be a member of it)."""
    ws = authz.require_workspace(user, workspace_id, "read").workspace_id if workspace_id else None
    where_g, params_g = scope_sql(user, "g")
    where_u, params_u = scope_sql(user, "u")
    ws_g = " AND g.workspace_id = %s" if ws else ""
    ws_u = " AND u.workspace_id = %s" if ws else ""
    sql = f"""
        SELECT id, kind, label, document_id,
               (extract(epoch FROM created_at) * 1000)::bigint AS created_at_ms
        FROM (
            SELECT g.id::text AS id, 'generated' AS kind, g.prompt AS label,
                   NULL::text AS document_id, g.created_at
              FROM generated_images g
             WHERE {where_g}{ws_g}
            UNION ALL
            SELECT u.id::text, 'uploaded', u.filename, u.document_id::text, u.created_at
              FROM uploaded_images u
             WHERE {where_u}{ws_u}
        ) x
        ORDER BY created_at DESC
        LIMIT 500"""
    args = [*params_g, *([ws] if ws else []), *params_u, *([ws] if ws else [])]
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def _get(table, user, image_id) -> dict:
    try:
        iid = as_uuid(image_id)
    except LookupError:
        raise LookupError("Image not found.")
    where, params = scope_sql(user, "i")
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT i.mime, i.data FROM {table} i WHERE i.id = %s AND {where}",
            [iid, *params],
        ).fetchone()
    if not row:
        raise LookupError("Image not found.")
    return row


def get_image(user, image_id) -> dict:
    return _get("generated_images", user, image_id)


def get_upload(user, image_id) -> dict:
    return _get("uploaded_images", user, image_id)


def get_uploads_for_documents(user, document_ids, limit=4) -> list[dict]:
    """Originals of the images attached to a chat message (found by the document id the upload created).
    Same workspace rule as everything else.

    Only images whose text could NOT be read (OCR found nothing, so they are not indexed) are returned:
    for every other image the extracted text is already searchable, and sending the picture again with
    every later question made the model answer from an old picture instead of the document asked about."""
    ids = []
    for d in (document_ids or [])[:limit * 2]:
        try:
            ids.append(as_uuid(d))
        except LookupError:
            pass
    if not ids:
        return []
    where, params = scope_sql(user, "u")
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT u.mime, u.data, u.filename FROM uploaded_images u
                JOIN documents d ON d.id = u.document_id
                WHERE u.document_id = ANY(%s::uuid[]) AND {where}
                  AND d.status <> 'indexed'
                ORDER BY u.created_at DESC LIMIT %s""",
            [ids, *params, limit],
        ).fetchall()


def _writable(conn, table, user, image_id) -> str:
    """The id of an image this user may change or delete: their own, or any in their workspaces with delete rights."""
    try:
        iid = as_uuid(image_id)
    except LookupError:
        raise LookupError("Image not found.")
    where, params = scope_sql(user, "i")
    row = conn.execute(
        f"SELECT i.created_by::text AS created_by FROM {table} i WHERE i.id = %s AND {where}",
        [iid, *params],
    ).fetchone()
    if not row:
        raise LookupError("Image not found.")
    if not (user.can("delete_any") or str(row["created_by"]) == str(user.id)):
        raise PermissionError("You can only change your own images.")
    return iid


def delete_image(user, image_id) -> None:
    with get_conn() as conn:
        iid = _writable(conn, "generated_images", user, image_id)
        conn.execute("DELETE FROM generated_images WHERE id = %s", [iid])


def delete_upload(user, image_id) -> None:
    with get_conn() as conn:
        iid = _writable(conn, "uploaded_images", user, image_id)
        conn.execute("DELETE FROM uploaded_images WHERE id = %s", [iid])


def rename_image(user, image_id, label) -> None:
    with get_conn() as conn:
        iid = _writable(conn, "generated_images", user, image_id)
        conn.execute("UPDATE generated_images SET prompt = %s WHERE id = %s", [label[:2000], iid])


def rename_upload(user, image_id, label) -> None:
    with get_conn() as conn:
        iid = _writable(conn, "uploaded_images", user, image_id)
        conn.execute("UPDATE uploaded_images SET filename = %s WHERE id = %s", [label[:300], iid])


def find_uploads(user, workspace_id, ref, limit=3) -> list[dict]:
    ref = (ref or "").strip()
    if not ref:
        return []
    ws = authz.as_uuid(workspace_id, "Workspace")
    like = "%" + ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    where, params = scope_sql(user, "u")
    with get_conn() as conn:
        return conn.execute(
            f"""SELECT u.id::text AS id, u.filename, u.mime, u.data FROM uploaded_images u
                WHERE {where} AND u.workspace_id = %s
                  AND (u.id::text = %s OR u.filename ILIKE %s)
                ORDER BY (u.filename ILIKE %s) DESC, u.created_at DESC LIMIT %s""",
            [*params, ws, ref, like, ref, limit],
        ).fetchall()