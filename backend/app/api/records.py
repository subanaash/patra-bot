import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.core import authz
from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN
from app.core.validation import Id as BodyId
from app.repositories import documents as docs_repo
from app.repositories import records as records_repo
from app.services.ai_service import extract_table
from app.agent.harness.organization import record_columns

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/records", tags=["Records"])

# A record type is a short label such as "invoice", "contract" or one the organization defined (any language).
RECORD_TYPE_PATTERN = r"^[\w][\w \-]{0,39}$"


class ExtractRequest(BaseModel):
    document_id: BodyId
    record_type: str = Field(default="generic", min_length=1, max_length=40, pattern=RECORD_TYPE_PATTERN)


@router.post("/extract")
async def extract(request: ExtractRequest, user: Principal = Depends(current_user)):
    if not user.can("extract"):
        raise HTTPException(status_code=403, detail="Your role cannot extract records.")
    try:
        doc = await run_in_threadpool(docs_repo.get_document, user, request.document_id)
        # the user must be allowed to extract in the workspace this document lives in
        await run_in_threadpool(authz.require_workspace, user, doc["workspace_id"], "extract")
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))

    try:
        columns = await run_in_threadpool(record_columns, user.organization_id, request.record_type)
        table = await extract_table(doc["full_text"], request.record_type, columns)
    except Exception as exc:
        logger.exception("Extraction failed")
        raise HTTPException(status_code=500, detail="Extraction failed. Please try again.") from exc

    await run_in_threadpool(
        records_repo.save_table, doc["id"], doc["department_id"], request.record_type, table
    )
    return {"document_id": doc["id"], "record_type": request.record_type, **table}


@router.get("")
async def list_records(
    record_type: Annotated[str | None, Query(max_length=40, pattern=RECORD_TYPE_PATTERN)] = None,
    document_id: Annotated[str | None, Query(max_length=64, pattern=ID_PATTERN)] = None,
    user: Principal = Depends(current_user),
):
    try:
        rows = await run_in_threadpool(records_repo.list_records, user, record_type, document_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    return {"records": rows}