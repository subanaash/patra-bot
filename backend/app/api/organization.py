from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

import app.agent.skills
from app.core import authz
from app.core.security import Principal, current_user
from app.core.validation import block, line
from app.agent.harness import organization, permissions
from app.agent.harness.registry import SKILLS
from app.repositories import organization as repo

router = APIRouter(prefix="/api/organization", tags=["Organization"])

POLICY_VALUES = ("allow", "ask", "deny")
SkillName = Annotated[str, Field(min_length=1, max_length=100)]


class OrganizationIn(BaseModel):
    name: line(0, 200) = ""
    description: block(0, 2000) = ""
    rules: block(0, 3000) = ""
    skills: list[SkillName] | None = Field(default=None, max_length=100)  # null = all skills
    record_templates: dict[str, str] = Field(default_factory=dict, max_length=50)
    # {tool name: "allow" | "ask" | "deny"}. null = leave the saved policies as they are.
    tool_policies: dict[str, str] | None = Field(default=None, max_length=100)

    @field_validator("skills")
    @classmethod
    def _skills(cls, value):
        return None if value is None else list(dict.fromkeys(s.strip() for s in value if s.strip()))

    @field_validator("record_templates")
    @classmethod
    def _templates(cls, value):
        """{record type: comma-separated column names}. Names are tidied; sizes are limited."""
        clean = {}
        for key, columns in value.items():
            key = " ".join(key.replace("\x00", "").split())
            columns = columns.replace("\x00", "").strip()
            if not key or len(key) > 40:
                raise ValueError("Record type names must be 1 to 40 characters.")
            if len(columns) > 1000:
                raise ValueError("A column list may have at most 1000 characters.")
            clean[key] = columns
        return clean

    @field_validator("tool_policies")
    @classmethod
    def _policies(cls, value):
        if value is None:
            return None
        clean = {}
        for name, policy in value.items():
            name, policy = name.strip(), policy.strip().lower()
            if not name or len(name) > 100:
                raise ValueError("Tool names must be 1 to 100 characters.")
            if policy not in POLICY_VALUES:
                raise ValueError(f"A tool policy must be one of: {', '.join(POLICY_VALUES)}.")
            clean[name] = policy
        return clean


def _admin_only(user: Principal) -> None:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only organization admins can manage the organization profile.")


@router.get("")
async def read_profile(user: Principal = Depends(current_user)):
    _admin_only(user)
    row = await run_in_threadpool(repo.get, user.organization_id)
    return {
        **row,
        "available_skills": sorted(SKILLS),
        # every tool with its risk level and the policy that applies now (allow / ask / deny)
        "tools": permissions.catalog(SKILLS, row.get("tool_policies")),
    }


@router.put("")
async def save_profile(body: OrganizationIn, user: Principal = Depends(current_user)):
    _admin_only(user)
    unknown = [s for s in (body.skills or []) if s not in SKILLS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown skills: {', '.join(unknown)[:300]}")
    try:
        policies = None if body.tool_policies is None else permissions.clean_policies(body.tool_policies, SKILLS)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    before = (await run_in_threadpool(repo.get, user.organization_id)).get("tool_policies") or {}
    await run_in_threadpool(
        repo.update, user.organization_id, body.name, body.description, body.rules, body.skills,
        body.record_templates, policies,
    )
    organization.invalidate(user.organization_id)
    if policies is not None and policies != before:
        changes = {
            name: {"from": permissions.effective_policy(name, before), "to": permissions.effective_policy(name, policies)}
            for name in SKILLS
            if permissions.effective_policy(name, before) != permissions.effective_policy(name, policies)
        }
        await run_in_threadpool(
            authz.audit, user, "organization.tool_policies_changed", None, "organization", user.organization_id,
            {"changes": changes},
        )
    return {"saved": True}