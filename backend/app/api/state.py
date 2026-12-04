from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.core.authz import Forbidden, NotFound, http_error
from app.core.security import Principal, current_user
from app.core.validation import check_json
from app.repositories import workspace_state as repo

router = APIRouter(prefix="/api", tags=["Workspaces and chats"])

# Chat ids are made by the page, so a few more characters are allowed than in other ids ("." and ":").
CLIENT_ID_PATTERN = r"^[A-Za-z0-9_.:-]+$"

# one shared *type*, not one shared Path() object: each parameter keeps its own name
ItemId = Annotated[str, Path(min_length=1, max_length=100, pattern=CLIENT_ID_PATTERN)]

MAX_MESSAGES_BYTES = 5 * 1024 * 1024    # all messages of one chat, as JSON
MAX_TIMESTAMP_MS = 4_102_444_800_000    # 1 Jan 2100, in milliseconds


def _no_nul(value: str) -> str:
    return value.replace("\x00", "")


class ConversationBody(BaseModel):
    workspace_id: str = Field(default="default", max_length=100)
    title: str = "New chat"
    pinned: bool = False
    document_ids: list[Any] = Field(default_factory=list)
    messages: list[Any] = Field(default_factory=list)

    @field_validator("workspace_id", mode="before")
    @classmethod
    def _ws(cls, v):
        return _no_nul(str(v))[:100] if v else "default"

    @field_validator("title", mode="before")
    @classmethod
    def _title(cls, v):
        title = " ".join(_no_nul(str(v)).split()) if v else ""
        return (title or "New chat")[:200]

    @field_validator("document_ids", mode="before")
    @classmethod
    def _docs(cls, v):
        return [_no_nul(str(x))[:100] for x in (v or []) if x is not None][:500]

    @field_validator("messages", mode="before")
    @classmethod
    def _msgs(cls, v):
        return [m for m in (v or []) if isinstance(m, dict)][-1000:]

    @field_validator("messages")
    @classmethod
    def _msgs_size(cls, v):
        # a chat may be long, but not unbounded (and it may not hold NUL characters, which Postgres rejects)
        return check_json(v, max_bytes=MAX_MESSAGES_BYTES, max_depth=12)


class ActivityItem(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    ts: int = Field(ge=0, le=MAX_TIMESTAMP_MS)
    type: str = Field(min_length=1, max_length=40)
    label: str = Field(default="", max_length=200)
    workspace_id: str = Field(min_length=1, max_length=100)

    @field_validator("id", "type", "label", "workspace_id", mode="after")
    @classmethod
    def _clean(cls, v):
        return " ".join(_no_nul(v).split())


class ActivityBatch(BaseModel):
    items: list[ActivityItem] = Field(default_factory=list, max_length=1000)


@router.get("/state")
async def get_state(user: Principal = Depends(current_user)):
    """Everything the app needs after sign-in: your workspaces, and the chats and activity inside them."""
    return await run_in_threadpool(repo.load_state, user)


@router.put("/conversations/{conversation_id}")
async def put_conversation(conversation_id: ItemId, body: ConversationBody, user: Principal = Depends(current_user)):
    try:
        rev = await run_in_threadpool(
            repo.save_conversation, user, conversation_id, body.workspace_id, body.title, body.pinned,
            body.document_ids, body.messages,
        )
    except (NotFound, Forbidden) as error:
        raise http_error(error)
    return {"id": conversation_id, "rev": rev}


@router.delete("/conversations/{conversation_id}")
async def remove_conversation(conversation_id: ItemId, user: Principal = Depends(current_user)):
    try:
        await run_in_threadpool(repo.delete_conversation, user, conversation_id)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))
    return {"deleted": conversation_id}


@router.post("/activity")
async def post_activity(body: ActivityBatch, user: Principal = Depends(current_user)):
    await run_in_threadpool(repo.add_activity, user, [i.model_dump() for i in body.items])
    return {"saved": len(body.items)}