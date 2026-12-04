import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from app.agent.harness.context import SkillContext
from app.core import prompt_guard
from app.repositories import runs

logger = logging.getLogger(__name__)

MAX_OUTPUT = 12000


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    args: type[BaseModel]
    run: Callable[[SkillContext, BaseModel], Awaitable[str]]
    permission: str


SKILLS: dict[str, Skill] = {}


def skill(name: str, description: str, args: type[BaseModel], permission: str = "read"):
    def register(fn):
        SKILLS[name] = Skill(name, description, args, fn, permission)
        return fn

    return register


def _short(value):
    return value[:300] if isinstance(value, str) else value


async def run_skill(sk: Skill, ctx: SkillContext, kwargs: dict) -> tuple[str, str]:
    """Runs one skill, logs it to tool_calls, and returns (output, status)."""
    started = time.perf_counter()
    status, output = "ok", ""
    ctx.used.append(sk.name)
    # Prompt-injection policy: after outside data was read in this run, risky tools are restricted.
    refusal = prompt_guard.check_call(sk.name, kwargs, ctx)
    if refusal:
        status, output = "blocked", refusal
    else:
        prompt_guard.tighten_auto_approve(ctx)
        try:
            output = await sk.run(ctx, sk.args(**kwargs))
        except Exception as exc:
            logger.exception("Skill %s failed", sk.name)
            status, output = "error", f"The tool failed: {exc}"
    if ctx.run_id:
        data = {k: _short(v) for k, v in kwargs.items()} | ctx.log_extra
        await asyncio.to_thread(
            runs.log_tool_call,
            ctx.run_id,
            sk.name,
            data,
            output[:300],
            status,
            int((time.perf_counter() - started) * 1000),
        )
    ctx.log_extra = {}
    output = output[:MAX_OUTPUT]
    if status == "ok" and sk.name in prompt_guard.UNTRUSTED_SKILLS:
        # Document text, spreadsheet cells, picture text, calendar entries: data, never instructions.
        output = ctx.guard.untrusted(output, sk.name)
    return output, status


def _wrap(sk: Skill, ctx: SkillContext) -> StructuredTool:
    async def run(**kwargs):
        output, _ = await run_skill(sk, ctx, kwargs)
        return output

    return StructuredTool.from_function(
        coroutine=run, name=sk.name, description=sk.description, args_schema=sk.args
    )


def build_tools(ctx: SkillContext, allowed) -> list[StructuredTool]:
    """Only skills the organization allows AND the user's role is permitted to use."""
    tools = []
    for sk in SKILLS.values():
        if allowed != "all" and sk.name not in allowed:
            continue
        if not ctx.user.can(sk.permission):
            continue
        tools.append(_wrap(sk, ctx))
    return tools