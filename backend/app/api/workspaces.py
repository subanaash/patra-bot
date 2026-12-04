"""Workspace management API.

The organization always comes from the signed-in user. A workspace id in a URL is only ever looked up in the
database together with that organization and the user's membership, so changing the id in a request
gives "404 not found", never someone else's data.
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.core.authz import ASSIGNABLE_ROLES, Forbidden, NotFound
from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN, Email, bounded_json, block, choice, line
from app.core.validation import Id as BodyId
from app.repositories import workspaces as repo
from app.repositories.admin import Conflict

router = APIRouter(prefix="/api", tags=["Workspaces"])

# ids in the URL: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]

WorkspaceRole = choice("role", ASSIGNABLE_ROLES)          # admin | member | viewer
Visibility = choice("visibility", ("private", "shared"))


async def _run(fn, *args):
    """Runs a repository call and turns its errors into proper HTTP responses."""
    try:
        return await run_in_threadpool(fn, *args)
    except (NotFound, LookupError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (Forbidden, PermissionError) as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Conflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class WorkspaceCreate(BaseModel):
    name: line(1, 200)
    description: block(0, 1000) = ""
    department_id: BodyId | None = None   # defaults to the person's own department


class WorkspacePatch(BaseModel):
    name: line(1, 200) | None = None
    description: block(0, 1000) | None = None


class RoleBody(BaseModel):
    role: WorkspaceRole


class InviteBody(BaseModel):
    email: Email
    role: WorkspaceRole = "member"


class TransferBody(BaseModel):
    new_owner_id: BodyId
    # must equal the workspace name exactly, so it is compared as typed (not re-formatted)
    confirm_name: str = Field(min_length=1, max_length=200)


class SettingsBody(BaseModel):
    instructions: block(0, 4000) | None = None
    settings: Annotated[dict[str, Any], bounded_json(max_bytes=16_000, max_depth=5)] | None = None
    visibility: Visibility | None = None


# ---- workspaces -----------------------------------------------------------------------------


@router.post("/workspaces", status_code=201)
async def create_workspace(body: WorkspaceCreate, user: Principal = Depends(current_user)):
    return await _run(repo.create_workspace, user, body.name, body.description, body.department_id)


@router.get("/workspaces")
async def list_workspaces(user: Principal = Depends(current_user)):
    return {"workspaces": await _run(repo.list_workspaces, user)}


@router.get("/workspaces/{workspace_id}")
async def get_workspace(workspace_id: Id, user: Principal = Depends(current_user)):
    return await _run(repo.get_workspace, user, workspace_id)


@router.patch("/workspaces/{workspace_id}")
async def rename_workspace(workspace_id: Id, body: WorkspacePatch, user: Principal = Depends(current_user)):
    return await _run(repo.rename_workspace, user, workspace_id, body.name, body.description)


@router.delete("/workspaces/{workspace_id}")
async def delete_workspace(workspace_id: Id, confirm_name: str = Query(default="", max_length=200),
                           user: Principal = Depends(current_user)):
    await _run(repo.delete_workspace, user, workspace_id, confirm_name)
    return {"deleted": True}


# ---- settings -----------------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}/settings")
async def get_settings(workspace_id: Id, user: Principal = Depends(current_user)):
    return await _run(repo.get_settings, user, workspace_id)


@router.put("/workspaces/{workspace_id}/settings")
async def update_settings(workspace_id: Id, body: SettingsBody, user: Principal = Depends(current_user)):
    return await _run(repo.update_settings, user, workspace_id, body.instructions, body.settings, body.visibility)


# ---- members --------------------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}/members")
async def list_members(workspace_id: Id, user: Principal = Depends(current_user)):
    return {"members": await _run(repo.list_members, user, workspace_id)}


@router.patch("/workspaces/{workspace_id}/members/{user_id}")
async def change_member_role(workspace_id: Id, user_id: Id, body: RoleBody, user: Principal = Depends(current_user)):
    return {"members": await _run(repo.update_member_role, user, workspace_id, user_id, body.role)}


@router.delete("/workspaces/{workspace_id}/members/{user_id}")
async def remove_member(workspace_id: Id, user_id: Id, user: Principal = Depends(current_user)):
    await _run(repo.remove_member, user, workspace_id, user_id)
    return {"removed": True}


@router.post("/workspaces/{workspace_id}/transfer-ownership")
async def transfer_ownership(workspace_id: Id, body: TransferBody, user: Principal = Depends(current_user)):
    return {"members": await _run(repo.transfer_ownership, user, workspace_id, body.new_owner_id, body.confirm_name)}


# ---- invitations (managed from the workspace) ---------------------------------------------------


@router.get("/workspaces/{workspace_id}/invitations")
async def list_workspace_invitations(workspace_id: Id, user: Principal = Depends(current_user)):
    return {"invitations": await _run(repo.list_workspace_invitations, user, workspace_id)}


@router.post("/workspaces/{workspace_id}/invitations", status_code=201)
async def invite(workspace_id: Id, body: InviteBody, user: Principal = Depends(current_user)):
    return await _run(repo.invite, user, workspace_id, body.email, body.role)


@router.delete("/workspaces/{workspace_id}/invitations/{invitation_id}")
async def revoke_invitation(workspace_id: Id, invitation_id: Id, user: Principal = Depends(current_user)):
    await _run(repo.revoke_invitation, user, workspace_id, invitation_id)
    return {"revoked": True}


# ---- invitations (answered by the invited person) -------------------------------------------------


@router.get("/invitations")
async def my_invitations(user: Principal = Depends(current_user)):
    return {"invitations": await _run(repo.my_invitations, user)}


@router.post("/invitations/{invitation_id}/accept")
async def accept_invitation(invitation_id: Id, user: Principal = Depends(current_user)):
    return await _run(repo.respond_to_invitation, user, invitation_id, True)


@router.post("/invitations/{invitation_id}/decline")
async def decline_invitation(invitation_id: Id, user: Principal = Depends(current_user)):
    return await _run(repo.respond_to_invitation, user, invitation_id, False)