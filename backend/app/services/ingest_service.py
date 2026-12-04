import logging
import tempfile
import uuid
from pathlib import Path

from app.core import authz
from app.repositories import documents as repo
from app.repositories import images as images_repo
from app.services import dataset_service, ocr_service, rag_service
from app.services.document_service import (
    IMAGE_EXTENSIONS,
    MAX_FILE_SIZE,
    extract_document,
    is_blocked,
)

logger = logging.getLogger(__name__)

SPREADSHEET_EXTENSIONS = (".csv", ".xlsx", ".xlsm")


def _image_for_library(file_bytes: bytes, ext: str):
    """(bytes, mime) a browser can show, or None. Formats like TIFF/BMP/GIF are kept as PNG."""
    if ext in images_repo.UPLOAD_MIME:
        return file_bytes, images_repo.UPLOAD_MIME[ext]
    try:
        return ocr_service.to_png(file_bytes), "image/png"
    except Exception:
        return None


def process_document(user, filename: str, file_bytes: bytes, workspace_id: str, department_id: str | None = None):
    """Reads, indexes and stores one file in a workspace.

    The user must be a member of the workspace with permission to upload (NotFound / Forbidden otherwise).
    The department always comes from the workspace; a department id sent by the client is ignored.
    """
    if not user.can("upload"):
        raise PermissionError("Your role cannot upload documents.")
    access = authz.require_workspace(user, workspace_id, "upload")
    workspace_id = access.workspace_id
    department_id = access.department_id
    if not department_id:
        raise ValueError("This workspace has no department yet.")

    name = Path(filename).name
    ext = Path(name).suffix.lower()
    if len(ext) > 12:  # not a real extension
        ext = ""
    if is_blocked(ext):
        raise ValueError("This file type (program or system file) cannot be uploaded.")
    if not file_bytes:
        raise ValueError("The uploaded file is empty.")
    if len(file_bytes) > MAX_FILE_SIZE:
        raise ValueError("File exceeds the 20 MB limit.")

    # Any file type is accepted: extract_document reads it by extension, or by content if unknown.
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"original{ext}"
            path.write_bytes(file_bytes)
            pages = extract_document(path)
    except ValueError:
        raise  # already a clear message for the user (password-protected, unsupported, ...)
    except Exception as exc:
        logger.exception("Could not read file")
        raise ValueError("Could not read this file. It may be corrupted.") from exc

    for p in pages:
        p["text"] = (p.get("text") or "").replace("\x00", "")  # Postgres rejects NUL characters
    full_text = "\n\n".join(p["text"] for p in pages)

    ocr_used = any(p.get("ocr") for p in pages)
    ocr_skipped = sum(1 for p in pages if p.get("ocr_skipped"))

    chunks, index_error = [], None
    if not full_text.strip():
        status = "no_text_found"
    else:
        try:
            chunks = rag_service.embed_chunks(rag_service.build_chunks(pages))
            status = "indexed"
        except Exception as exc:
            logger.exception("Indexing failed")
            index_error, status, chunks = str(exc), "processed_not_indexed", []

    document_id = repo.create_document(
        user.id, department_id, workspace_id, name, ext, len(file_bytes), status, full_text, chunks
    )

    # keep the picture so it appears in the Images library (never block the upload if this fails)
    if ext in IMAGE_EXTENSIONS:
        try:
            kept = _image_for_library(file_bytes, ext)
            if kept:
                images_repo.save_upload(user, department_id, workspace_id, document_id, name, kept[1], kept[0])
        except Exception:
            logger.exception("Could not keep the original image")

    datasets, dataset_error = [], None
    if ext in SPREADSHEET_EXTENSIONS:
        try:
            datasets = dataset_service.load_tables(department_id, document_id, file_bytes, ext, Path(name).stem)
        except Exception as exc:
            logger.exception("Spreadsheet tables could not be created")
            dataset_error = str(exc)

    warning = None
    if status == "no_text_found":
        warning = "No readable text was found in this file."
    elif ocr_skipped:
        warning = f"Text was read from the first pages only; {ocr_skipped} scanned page(s) were skipped (page limit)."

    return {
        "document_id": document_id,
        "filename": name,
        "file_type": ext,
        "character_count": len(full_text),
        "page_count": len([p for p in pages if p["page"] is not None]),
        "preview": full_text[:1000],
        "status": status,
        "chunk_count": len(chunks),
        "index_error": index_error,
        "ocr_used": ocr_used,
        "ocr_pages_skipped": ocr_skipped,
        "warning": warning,
        "datasets": datasets,
        "dataset_error": dataset_error,
    }


def delete_document(user, document_id: str) -> None:
    row = repo.get_document(user, document_id)  # documents of workspaces you are not in look like "not found"
    access = authz.require_workspace(user, row["workspace_id"], "read")
    own = row["owner_id"] == user.id
    can_any = access.can("delete_document_any") and user.can("delete_any")
    can_own = own and access.can("upload") and user.can("delete_own")
    if not (can_any or can_own):
        raise PermissionError("You can only delete your own documents.")
    repo.delete_document(document_id)