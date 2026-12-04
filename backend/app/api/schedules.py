"""The user's scheduled tasks: create, list, pause, run now, delete."""
import asyncio
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.core import authz
from app.core.config import settings
from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN, Email, LanguageOrAuto, block, choice, line
from app.core.validation import Id as BodyId
from app.repositories import schedules as repo
from app.services import scheduler, schedule_service

router = APIRouter(prefix="/api/schedules", tags=["Schedules"])

# ids in the URL: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]

Recurrence = choice("recurrence", schedule_service.RECURRENCES)


def _need(user: Principal) -> None:
    if not user.can("schedule"):
        raise HTTPException(status_code=403, detail="Your account role does not allow this.")


class TaskIn(BaseModel):
    title: line(1, schedule_service.MAX_TITLE)
    instruction: block(1, schedule_service.MAX_INSTRUCTION)
    # the service checks the exact date format and gives a friendly message
    run_at: line(10, 40) = Field(description="Local time, 'YYYY-MM-DD HH:MM'")
    recurrence: Recurrence = "none"
    # an IANA name such as Asia/Kathmandu; "" = the server default. The service checks that it exists.
    timezone: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_+\-/]*$")
    workspace_id: BodyId | None = None
    document_ids: list[BodyId] = Field(default_factory=list, max_length=50)
    language: LanguageOrAuto | None = None


class TaskPatch(BaseModel):
    title: line(1, schedule_service.MAX_TITLE) | None = None
    instruction: block(1, schedule_service.MAX_INSTRUCTION) | None = None
    status: str | None = Field(default=None, pattern="^(active|paused)$")
    auto_approve: bool | None = None
    allowed_recipients: list[Email] | None = Field(default=None, max_length=50)


@router.get("")
async def list_tasks(user: Principal = Depends(current_user)):
    _need(user)
    return {"tasks": await run_in_threadpool(repo.list_tasks, user.id)}


@router.post("")
async def create_task(body: TaskIn, user: Principal = Depends(current_user)):
    _need(user)
    try:
        title, instruction, anchor, tz, rec = schedule_service.validate_new_task(
            body.title, body.instruction, body.run_at, body.timezone, body.recurrence
        )
    except schedule_service.ScheduleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if await run_in_threadpool(repo.count_open_tasks, user.id) >= settings.schedule_max_per_user:
        raise HTTPException(status_code=409, detail=f"You already have {settings.schedule_max_per_user} scheduled tasks. Delete one first.")
    workspace_id = None
    if body.workspace_id:
        try:
            workspace_id = authz.require_workspace(user, body.workspace_id, "chat").workspace_id
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
    task = await run_in_threadpool(
        lambda: repo.create_task(
            user, workspace_id=workspace_id, title=title, instruction=instruction, recurrence=rec,
            timezone=tz, anchor_at=anchor, mode="auto" if workspace_id else "general",
            document_ids=list(dict.fromkeys(body.document_ids)) if workspace_id else [], language=body.language,
        )
    )
    authz.audit(user, "schedule.created", workspace_id, "scheduled_task", task["id"], {"recurrence": rec})
    return task


@router.get("/{task_id}")
async def get_task(task_id: Id, user: Principal = Depends(current_user)):
    _need(user)
    try:
        return await run_in_threadpool(repo.get_task, user.id, task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/{task_id}")
async def update_task(task_id: Id, body: TaskPatch, user: Principal = Depends(current_user)):
    _need(user)
    try:
        task = await run_in_threadpool(repo.get_task, user.id, task_id)
        # (title / instruction lengths are already checked by TaskPatch)
        fields = body.model_dump(exclude_none=True)
        if "allowed_recipients" in fields:
            fields["allowed_recipients"] = list(dict.fromkeys(fields["allowed_recipients"]))
        if fields.get("status") == "active" and task["status"] != "active":
            nxt = schedule_service.next_occurrence(
                task["anchor_at"], task["recurrence"], task["timezone"], datetime.now(timezone.utc)
            )
            if nxt is None:
                raise HTTPException(status_code=409, detail="This one-time task is in the past and cannot be resumed.")
            fields["next_run_at"] = nxt
        return await run_in_threadpool(repo.update_task, user.id, task_id, fields)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{task_id}/run")
async def run_now(task_id: Id, user: Principal = Depends(current_user)):
    """Runs the task once now, without changing its schedule."""
    _need(user)
    try:
        await run_in_threadpool(repo.get_task, user.id, task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    claimed = await run_in_threadpool(repo.claim_one, user.id, task_id)
    if not claimed:
        raise HTTPException(status_code=409, detail="This task is already running or cannot run now.")
    asyncio.create_task(scheduler.run_task(claimed, advance=False, trigger="manual"))
    return {"started": True}


@router.get("/{task_id}/runs")
async def task_runs(task_id: Id, user: Principal = Depends(current_user)):
    _need(user)
    try:
        return {"runs": await run_in_threadpool(repo.list_task_runs, user.id, task_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{task_id}")
async def delete_task(task_id: Id, user: Principal = Depends(current_user)):
    _need(user)
    try:
        await run_in_threadpool(repo.delete_task, user.id, task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"deleted": True}