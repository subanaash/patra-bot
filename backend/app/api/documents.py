from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN
from app.repositories import documents as repo
from app.services import ingest_service

router = APIRouter(prefix="/api/documents", tags=["Documents"])

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB
MAX_FILENAME_LENGTH = 255

# ids in the URL / form: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    workspace_id: Annotated[str, Form(min_length=1, max_length=64, pattern=ID_PATTERN)] = "default",
    # ignored: the department always comes from the workspace
    department_id: Annotated[str | None, Form(max_length=64, pattern=ID_PATTERN)] = None,
    user: Principal = Depends(current_user),
):
    try:
        filename = (file.filename or "").replace("\x00", "").strip()
        if not filename:
            raise HTTPException(status_code=400, detail="No filename provided.")
        if len(filename) > MAX_FILENAME_LENGTH:
            raise HTTPException(status_code=400, detail=f"The file name is too long (max {MAX_FILENAME_LENGTH} characters).")

        file_bytes = await file.read(MAX_FILE_SIZE + 1)
        if not file_bytes:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        if len(file_bytes) > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail="File size exceeds the 20 MB limit.")

        return await run_in_threadpool(
            ingest_service.process_document, user, filename, file_bytes, workspace_id, department_id
        )
    except HTTPException:
        raise
    except LookupError as error:       # workspace not found, or you are not a member of it
        raise HTTPException(status_code=404, detail=str(error))
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except Exception:
        raise HTTPException(status_code=500, detail="Document processing failed.")
    finally:
        await file.close()


@router.get("")
async def list_all_documents(
    workspace_id: Annotated[str | None, Query(min_length=1, max_length=64, pattern=ID_PATTERN)] = None,
    user: Principal = Depends(current_user),
):
    try:
        return {"documents": await run_in_threadpool(repo.list_documents, user, workspace_id)}
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.delete("/{document_id}")
async def remove_document(document_id: Id, user: Principal = Depends(current_user)):
    try:
        await run_in_threadpool(ingest_service.delete_document, user, document_id)
        return {"deleted": document_id}
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))


@router.get("/{document_id}/passage")
async def get_passage(
    document_id: Id,
    chunk_id: Annotated[int, Query(ge=0, le=2_147_483_647)],
    user: Principal = Depends(current_user),
):
    try:
        return await run_in_threadpool(repo.get_passage, user, document_id, chunk_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))