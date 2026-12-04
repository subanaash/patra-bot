from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.core.security import Principal, current_user
from app.core.validation import ID_PATTERN, line
from app.repositories import images as repo

router = APIRouter(prefix="/api/images", tags=["Images"])

_HEADERS = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}

# ids in the URL: letters, digits, "-" and "_" only, at most 64 characters
Id = Annotated[str, Path(min_length=1, max_length=64, pattern=ID_PATTERN)]
WorkspaceId = Annotated[str, Query(min_length=1, max_length=64, pattern=ID_PATTERN)]


@router.get("")
async def list_images(workspace_id: WorkspaceId, user: Principal = Depends(current_user)):
    """The Images library: everything generated or uploaded in this workspace (you must be a member)."""
    try:
        return {"images": await run_in_threadpool(repo.list_images, user, workspace_id)}
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.get("/uploaded/{image_id}")
async def get_uploaded_image(image_id: Id, user: Principal = Depends(current_user)):
    try:
        row = await run_in_threadpool(repo.get_upload, user, image_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    return Response(content=bytes(row["data"]), media_type=row["mime"], headers=_HEADERS)


@router.get("/{image_id}")
async def get_image(image_id: Id, user: Principal = Depends(current_user)):
    try:
        row = await run_in_threadpool(repo.get_image, user, image_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    return Response(content=bytes(row["data"]), media_type=row["mime"], headers=_HEADERS)


class RenameBody(BaseModel):
    label: line(1, 200)      # an empty or whitespace-only name is answered with 422


async def _run(fn, *args):
    try:
        await run_in_threadpool(fn, *args)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))


@router.patch("/uploaded/{image_id}")
async def rename_uploaded_image(image_id: Id, body: RenameBody, user: Principal = Depends(current_user)):
    await _run(repo.rename_upload, user, image_id, body.label)
    return {"renamed": image_id}


@router.patch("/{image_id}")
async def rename_generated_image(image_id: Id, body: RenameBody, user: Principal = Depends(current_user)):
    await _run(repo.rename_image, user, image_id, body.label)
    return {"renamed": image_id}


@router.delete("/uploaded/{image_id}")
async def delete_uploaded_image(image_id: Id, user: Principal = Depends(current_user)):
    await _run(repo.delete_upload, user, image_id)
    return {"deleted": image_id}


@router.delete("/{image_id}")
async def delete_generated_image(image_id: Id, user: Principal = Depends(current_user)):
    await _run(repo.delete_image, user, image_id)
    return {"deleted": image_id}