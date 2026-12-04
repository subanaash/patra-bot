import asyncio
import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.core import authz
from app.core.security import Principal, current_user
from app.core.validation import Id, LanguageOrAuto, LongId, block, choice
from app.repositories import runs
from app.agent import run_agent

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["Chat"])

HISTORY_CONTENT_MAX = 20000


class HistoryItem(BaseModel):
    """One earlier message sent back by the page. Unknown keys are ignored; odd values are coerced, not rejected."""

    model_config = ConfigDict(extra="ignore")

    role: str = "user"
    content: str = ""

    @field_validator("role", mode="before")
    @classmethod
    def _role(cls, value):
        # only "user" and "assistant" exist for the model; anything else is treated as the assistant
        return "user" if value == "user" else "assistant"

    @field_validator("content", mode="before")
    @classmethod
    def _content(cls, value):
        if value is None:
            return ""
        return str(value).replace("\x00", "")[:HISTORY_CONTENT_MAX]


class ChatRequest(BaseModel):
    message: block(1, 10000)
    workspace_id: Id = "default"
    conversation_id: LongId | None = None
    document_ids: list[Id] = Field(default_factory=list, max_length=100)
    history: list[HistoryItem] = Field(default_factory=list, max_length=50)
    # "auto" = the agent may also search the organization's documents and data,
    # "general" = a normal assistant without access to the documents (it can still make images)
    mode: choice("mode", ("auto", "general")) = "auto"
    language: LanguageOrAuto | None = None
    image_document_ids: list[Id] = Field(default_factory=list, max_length=8)  # pictures attached to this chat


class ChatResponse(BaseModel):
    conversation_id: str
    intent: str
    response: str
    sources: list[dict] = Field(default_factory=list)
    table: dict | None = None
    images: list[dict] = Field(default_factory=list)   # [{id, prompt}], fetched from /api/images/{id}
    # emails / calendar events the assistant prepared: show Approve / Reject buttons that call /api/actions/{id}/approve
    actions: list[dict] = Field(default_factory=list)


def _valid_ids(values: list[str]) -> list[str]:
    """Keeps only well-formed UUIDs, without duplicates. (What the user may actually read is decided by the database queries.)"""
    ids = []
    for value in values:
        try:
            ids.append(authz.as_uuid(value))
        except authz.NotFound:
            continue
    return list(dict.fromkeys(ids))


@router.post("", response_model=ChatResponse)
@router.post("/", response_model=ChatResponse, include_in_schema=False)
async def chat(request: ChatRequest, user: Principal = Depends(current_user)):
    # The user must be a member of this workspace, with permission to chat in it.
    # A workspace they cannot use looks exactly like one that does not exist (404).
    try:
        access = await run_in_threadpool(authz.require_workspace, user, request.workspace_id, "chat")
    except (authz.NotFound, authz.Forbidden) as exc:
        raise authz.http_error(exc)

    conversation_id = request.conversation_id or str(uuid4())
    run_id = await asyncio.to_thread(
        runs.start_run, user, conversation_id, request.message, access.workspace_id
    )

    try:
        result = await run_agent(
            user,
            request.message,
            [item.model_dump() for item in request.history],
            access.workspace_id,
            _valid_ids(request.document_ids),
            request.mode,
            run_id,
            conversation_id=conversation_id,
            language=request.language or user.language or "auto",
            image_document_ids=_valid_ids(request.image_document_ids),
        )

        response = ChatResponse(
            conversation_id=conversation_id,
            intent=", ".join(result["used"]) or "general",
            response=result["text"],
            table=result["table"],
            images=result["images"],
            actions=result["actions"],
        )
        await asyncio.to_thread(runs.finish_run, run_id, response.intent, response.response, "ok")
        return response

    except Exception as exc:
        logger.exception("Chat failed")
        await asyncio.to_thread(runs.finish_run, run_id, None, None, "error", str(exc)[:500])
        text = str(exc).lower()
        if "429" in text or "quota" in text or "resource_exhausted" in text:
            raise HTTPException(
                status_code=429,
                detail="The AI service is busy or its quota is used up. Please wait a minute and try again.",
            ) from exc
        raise HTTPException(
            status_code=500,
            detail="Something went wrong on our side. Please try again in a moment.",
        ) from exc