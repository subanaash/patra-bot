from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.core.security import ORG_ROLES, PERMISSIONS, Principal, admin_user, people_manager
from app.core.validation import ID_PATTERN, Email, choice, line
from app.core.validation import Id as BodyId
from app.repositories import admin as repo

# Everything here works only inside the signed-in person's own organization (the organization comes from
# the database, not from the request). Organization admins manage everything in it; department admins only
# the ordinary members of their own department. Neither role opens a workspace's documents or chats.
router = APIRouter(prefix="/api/admin", tags=["Admin"])

# ids in the URL: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]

UserRole = choice("role", PERMISSIONS)                                          # admin | manager | member | viewer
OrgRole = choice("org_role", [r for r in ORG_ROLES if r != "owner"])            # 'owner' is created at registration only


async def _run(fn, *args):
    """Runs a repository call and turns its errors into proper HTTP responses."""
    try:
        return await run_in_threadpool(fn, *args)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except repo.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class DepartmentIn(BaseModel):
    name: line(1, 100)


class UserIn(BaseModel):
    email: Email
    name: line(1, 120)
    role: UserRole
    org_role: OrgRole | None = None      # admin | dept_admin | member (default: admin for role admin, else member)
    department_id: BodyId | None = None


class UserPatch(BaseModel):
    name: line(1, 120) | None = None
    role: UserRole | None = None
    org_role: OrgRole | None = None
    department_id: BodyId | None = None  # send null to clear (organization admins only)
    active: bool | None = None


@router.get("/roles")
async def list_roles(user: Principal = Depends(people_manager)):
    return {"roles": repo.roles(), "org_roles": ["admin", "dept_admin", "member"]}


@router.get("/departments")
async def list_departments(user: Principal = Depends(people_manager)):
    return {"departments": await _run(repo.list_departments, user)}


@router.post("/departments", status_code=201)
async def create_department(body: DepartmentIn, user: Principal = Depends(admin_user)):
    return await _run(repo.create_department, user, body.name)


@router.patch("/departments/{department_id}")
async def rename_department(department_id: Id, body: DepartmentIn, user: Principal = Depends(admin_user)):
    return await _run(repo.rename_department, user, department_id, body.name)


@router.delete("/departments/{department_id}")
async def delete_department(department_id: Id, user: Principal = Depends(admin_user)):
    await _run(repo.delete_department, user, department_id)
    return {"deleted": True}


@router.get("/users")
async def list_users(user: Principal = Depends(people_manager)):
    return {"users": await _run(repo.list_users, user)}


@router.post("/users", status_code=201)
async def create_user(body: UserIn, user: Principal = Depends(people_manager)):
    created, key = await _run(repo.create_user, user, body.email, body.name, body.role, body.department_id, body.org_role)
    # the key is shown this one time; only its hash is stored
    return {"user": created, "api_key": key}


@router.patch("/users/{user_id}")
async def update_user(user_id: Id, body: UserPatch, user: Principal = Depends(people_manager)):
    changes = body.model_dump(exclude_unset=True)
    for field in ("name", "role", "org_role", "active"):
        if field in changes and changes[field] is None:
            del changes[field]
    return {"user": await _run(repo.update_user, user, user_id, changes)}


@router.post("/users/{user_id}/rotate-key")
async def rotate_key(user_id: Id, user: Principal = Depends(people_manager)):
    updated, key = await _run(repo.rotate_key, user, user_id)
    return {"user": updated, "api_key": key}


@router.delete("/users/{user_id}")
async def delete_user(user_id: Id, user: Principal = Depends(people_manager)):
    await _run(repo.delete_user, user, user_id)
    return {"deleted": True}