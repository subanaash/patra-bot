"""Things the AI prepared and the user must approve: emails, calendar events and tool calls."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from starlette.concurrency import run_in_threadpool

import app.agent.skills  # noqa: F401  (registers every skill, needed to run approved tool calls)
from app.agent.harness import permissions
from app.agent.harness.organization import get_organization
from app.agent.harness.registry import SKILLS
from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN
from app.repositories import schedules as repo
from app.services import action_service

router = APIRouter(prefix="/api/actions", tags=["Actions"])

# ids in the URL: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]


def _need_schedule(user: Principal) -> None:
    if not user.can("schedule"):
        raise HTTPException(status_code=403, detail="Your account role does not allow this.")


async def _own_action(user: Principal, action_id: str) -> dict:
    """The action, only if it is yours. Emails and events also need the 'schedule' permission; a tool call is
    checked against its own tool's permission when it runs."""
    try:
        row = await run_in_threadpool(repo.get_action, user.id, action_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if row["kind"] != "tool_call":
        _need_schedule(user)
    return row


@router.get("/policies")
async def tool_policies(user: Principal = Depends(current_user)):
    """Which tools this person's organization lets the agent run at once, only with approval, or not at all."""
    org = await run_in_threadpool(get_organization, user.organization_id)
    tools = permissions.catalog(SKILLS, org.get("tool_policies"))
    listed = org["skills"]
    return {"tools": [
        {k: t[k] for k in ("name", "risk", "policy")}
        for t in tools
        if (listed is None or t["name"] in listed) and user.can(t["permission"])
    ]}


@router.get("")
async def list_actions(
    status: str | None = Query(default=None, pattern="^(pending|executed|rejected|failed|expired)$"),
    kind: str | None = Query(default=None, pattern="^(send_email|create_event|tool_call)$"),
    user: Principal = Depends(current_user),
):
    rows = await run_in_threadpool(repo.list_actions, user.id, status, 200 if kind else 50)
    return {"actions": [action_service.public(r) for r in rows if not kind or r["kind"] == kind]}


@router.get("/{action_id}")
async def get_action(action_id: Id, user: Principal = Depends(current_user)):
    try:
        return action_service.public(await run_in_threadpool(repo.get_action, user.id, action_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{action_id}/approve")
async def approve(action_id: Id, user: Principal = Depends(current_user)):
    """Sends the email / creates the event / runs the tool. Safe to call twice: the second call changes nothing."""
    await _own_action(user, action_id)
    try:
        return action_service.public(await action_service.approve(user, action_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except action_service.ActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/{action_id}/reject")
async def reject(action_id: Id, user: Principal = Depends(current_user)):
    await _own_action(user, action_id)
    try:
        return action_service.public(await action_service.reject(user, action_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except action_service.ActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))