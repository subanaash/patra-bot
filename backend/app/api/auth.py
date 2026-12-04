from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.agent.harness.prompts import normalize_language
from app.core.config import settings
from app.core.db import get_conn
from app.core.security import Principal, current_user
from app.repositories import organization as organization_repo

router = APIRouter(prefix="/api/auth", tags=["Auth"])


class LanguageBody(BaseModel):
    language: str


class RegisterBody(BaseModel):
    organization_name: str = Field(min_length=2, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/register", status_code=201)
async def register(body: RegisterBody):
    """A new company signs up: creates its organization and its first account (the owner).

    The API key in the answer is shown this one time; only its hash is stored. Turn this off for a closed
    deployment with REGISTRATION_OPEN=false (organizations are then created with the manage script).
    """
    if not settings.registration_open:
        raise HTTPException(status_code=403, detail="Self-service registration is turned off.")
    try:
        summary, key = await run_in_threadpool(
            organization_repo.register, body.organization_name, body.name, body.email
        )
    except FileExistsError as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {**summary, "api_key": key}


@router.get("/me")
async def me(user: Principal = Depends(current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "org_role": user.org_role,
        "organization": {"id": user.organization_id, "name": user.organization_name},
        "department": user.department_name,
        "department_id": user.department_id,
        "language": user.language,
    }


def _save_language(user_id: str, language: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE users SET language = %s WHERE id = %s", [language, user_id])


@router.put("/language")
async def set_language(body: LanguageBody, user: Principal = Depends(current_user)):
    code = normalize_language(body.language)
    if code == "auto":
        raise HTTPException(status_code=400, detail="Choose English, Nepali or Hindi.")
    await run_in_threadpool(_save_language, user.id, code)
    return {"language": code}