"""The scheduler: a background loop that runs due tasks as their owners.

Safe with several servers: tasks are claimed with row locks (see repositories/schedules.claim_due).
A task runs the normal agent with the task's instruction, AS the person who created it, so it sees only what
that person may see. Emails and calendar events follow the approval rules in action_service.
"""
import asyncio
import logging
from datetime import datetime, timezone

from app.agent import run_agent
from app.agent.harness.context import ScheduledInfo
from app.core import authz
from app.core.config import settings
from app.core.security import principal_by_id
from app.repositories import runs
from app.repositories import schedules as repo
from app.services import schedule_service

logger = logging.getLogger(__name__)

AUTO_PAUSE_AFTER = 3   # consecutive failures before a repeating task pauses itself

PROMPT = (
    "[Automated scheduled task: {title}]\n{instruction}\n\n"
    "This is an automated run: nobody is here to answer questions, so do the work with what you have. "
    "If the task needs an email or a calendar event, prepare it (it is reviewed according to the owner's approval "
    "settings). Do not create new scheduled tasks. Finish with a short report of what you did."
)


async def run_task(task: dict, *, advance: bool = True, trigger: str = "schedule") -> None:
    """Runs one already-claimed task and records everything. Never raises."""
    run_row = await asyncio.to_thread(repo.start_task_run, task["id"], trigger)
    ok, output, error, actions, run_id = False, None, None, 0, None
    try:
        user = await asyncio.to_thread(principal_by_id, task["user_id"])
        if not user or user.organization_id != task["organization_id"]:
            raise RuntimeError("The task's owner is no longer an active member.")
        workspace_id = task["workspace_id"] or ""
        if workspace_id:   # access is checked again on every run: it may have been removed since
            await asyncio.to_thread(authz.require_workspace, user, workspace_id, "chat")

        run_id = await asyncio.to_thread(runs.start_run, user, f"schedule-{task['id']}", task["title"])
        info = ScheduledInfo(task["id"], bool(task["auto_approve"]), list(task["allowed_recipients"] or []))
        result = await asyncio.wait_for(
            run_agent(
                user, PROMPT.format(title=task["title"], instruction=task["instruction"]), [], workspace_id,
                list(task["document_ids"] or []), task["mode"] if workspace_id else "general", run_id,
                conversation_id=f"schedule-{task['id']}", language=task["language"] or user.language or "auto",
                scheduled=info,
            ),
            timeout=settings.scheduler_task_timeout_seconds,
        )
        output, actions, ok = result["text"], len(result["actions"]), True
        await asyncio.to_thread(runs.finish_run, run_id, "scheduled", output, "ok")
    except Exception as exc:
        logger.exception("Scheduled task %s failed", task["id"])
        error = (str(exc) or exc.__class__.__name__)[:500]
        await asyncio.to_thread(runs.finish_run, run_id, None, None, "error", error)

    await asyncio.to_thread(repo.finish_task_run, run_row, ok=ok, output=output, error=error, actions=actions, run_id=run_id)

    next_at, status = None, "active"
    if advance:
        next_at = schedule_service.next_occurrence(
            task["anchor_at"], task["recurrence"], task["timezone"], datetime.now(timezone.utc)
        )
        if task["recurrence"] == "none":
            status = "completed" if ok else "failed"
        elif not ok and task["consecutive_failures"] + 1 >= AUTO_PAUSE_AFTER:
            status = "paused"
    await asyncio.to_thread(repo.finish_task, task["id"], ok=ok, advance=advance, next_run_at=next_at, status=status)


async def run_due_once() -> int:
    tasks = await asyncio.to_thread(repo.claim_due, settings.scheduler_max_concurrent * 2)
    if not tasks:
        return 0
    gate = asyncio.Semaphore(settings.scheduler_max_concurrent)

    async def guarded(task):
        async with gate:
            await run_task(task)

    await asyncio.gather(*(guarded(t) for t in tasks))
    return len(tasks)


async def loop() -> None:
    logger.info("Scheduler started (every %ss)", settings.scheduler_poll_seconds)
    while True:
        try:
            await asyncio.to_thread(repo.expire_old_actions)
            await run_due_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduler pass failed")
        await asyncio.sleep(settings.scheduler_poll_seconds)