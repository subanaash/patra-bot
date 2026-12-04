from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from app.core import authz
from app.core.security import Principal, admin_user
from app.repositories import audit as repo

# Organization owners and admins can read their own organization's audit trail. Nobody can change it.
router = APIRouter(prefix="/api/audit", tags=["Audit"])


@router.get("")
async def list_events(
    action: str | None = Query(default=None, max_length=80, description="Starts with, e.g. sql. or security."),
    actor_id: str | None = None,
    workspace_id: str | None = None,
    outcome: str | None = Query(default=None, pattern="^(success|denied|error)$"),
    before_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    user: Principal = Depends(admin_user),
):
    try:
        actor = authz.as_uuid(actor_id, "User") if actor_id else None
        workspace = authz.as_uuid(workspace_id, "Workspace") if workspace_id else None
    except authz.NotFound as exc:
        raise authz.http_error(exc)
    return await run_in_threadpool(repo.search, user, action, actor, workspace, outcome, before_id, limit)