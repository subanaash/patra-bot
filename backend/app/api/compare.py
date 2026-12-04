import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, model_validator
from starlette.concurrency import run_in_threadpool

from app.core.security import Principal, current_user
from app.core.validation import Id
from app.repositories import comparisons as comparisons_repo
from app.repositories import documents as repo
from app.services.ai_service import compare_texts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/compare", tags=["Compare"])


class CompareRequest(BaseModel):
    document_a: Id
    document_b: Id

    @model_validator(mode="after")
    def _two_different_documents(self):
        if self.document_a == self.document_b:
            raise ValueError("Choose two different documents to compare.")
        return self


@router.post("")
async def compare(request: CompareRequest, user: Principal = Depends(current_user)):
    try:
        a = await run_in_threadpool(repo.get_document, user, request.document_a)
        b = await run_in_threadpool(repo.get_document, user, request.document_b)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))

    try:
        result = await compare_texts(a["filename"], a["full_text"], b["filename"], b["full_text"])
    except Exception as exc:
        logger.exception("Comparison failed")
        raise HTTPException(status_code=500, detail="Comparison failed. Please try again.") from exc

    await run_in_threadpool(comparisons_repo.save_comparison, user, a, b, result)
    return result