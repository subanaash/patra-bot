"""Skills for scheduled agents, email and calendar.

Safety rules built into every skill here:
  * Emails and calendar events are only PREPARED. The user approves them (see services/action_service.py).
  * A scheduled run cannot create more scheduled tasks.
  * They are not offered through the MCP server.
"""
import asyncio
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.agent.harness.registry import skill
from app.core import authz
from app.core.config import settings
from app.repositories import schedules as repo
from app.services import action_service, google_service, schedule_service

NOT_HERE = "This is only available inside the Patra Bot chat and in scheduled tasks."


def _only_chat(ctx) -> bool:
    return ctx.source in ("chat", "scheduled")


class ScheduleArgs(BaseModel):
    title: str = Field(description="A short name for the task, for example 'Monday sales summary'.")
    instruction: str = Field(
        description=(
            "What the agent must do on every run, written as a complete, self-contained instruction: the task will "
            "run later with no chat history. Say clearly if an email or a calendar event is wanted "
            "(who to email, what it should contain)."
        )
    )
    run_at: str = Field(
        description="When the FIRST run happens, as local time 'YYYY-MM-DD HH:MM' (24-hour clock). "
        "Work it out from the current date and time you were given."
    )
    recurrence: str = Field(default="none", description="none (run once), daily, weekdays, weekly or monthly.")
    timezone: str = Field(default="", description="IANA time zone, for example Asia/Kathmandu. Leave empty for the default.")


class TaskIdArgs(BaseModel):
    task_id: str = Field(description="The task id from list_scheduled_tasks.")


class NoArgs(BaseModel):
    pass


class EmailArgs(BaseModel):
    to: list[str] = Field(description="Recipient email addresses. For 'email me' use the user's own email address.")
    subject: str = Field(description="One-line subject.")
    body: str = Field(description="The full email text, ready to send, in plain text.")
    cc: list[str] = Field(default_factory=list)


class EventArgs(BaseModel):
    title: str
    start: str = Field(description="Start, local time 'YYYY-MM-DD HH:MM' (24-hour clock).")
    end: str = Field(default="", description="End, same format. Leave empty to use duration_minutes.")
    duration_minutes: int = Field(default=30)
    timezone: str = Field(default="", description="IANA time zone. Leave empty for the default.")
    attendees: list[str] = Field(default_factory=list, description="Guest email addresses (they receive an invitation).")
    description: str = ""
    location: str = ""


class ListEventsArgs(BaseModel):
    start: str = Field(default="", description="Start of the window, 'YYYY-MM-DD HH:MM'. Empty = now.")
    end: str = Field(default="", description="End of the window. Empty = 7 days after start.")
    timezone: str = Field(default="", description="IANA time zone. Leave empty for the default.")


# ---- scheduled tasks -------------------------------------------------------------------------


@skill(
    "schedule_task",
    "Schedule a task to run automatically later, once or repeating (daily, weekdays, weekly, monthly). "
    "The task can include preparing emails and calendar events.",
    ScheduleArgs,
    permission="schedule",
)
async def schedule_task(ctx, args):
    if not _only_chat(ctx):
        return NOT_HERE
    if ctx.source == "scheduled":
        return "A scheduled task cannot create other scheduled tasks."
    try:
        title, instruction, anchor, tz, rec = schedule_service.validate_new_task(
            args.title, args.instruction, args.run_at, args.timezone, args.recurrence
        )
        if await asyncio.to_thread(repo.count_open_tasks, ctx.user.id) >= settings.schedule_max_per_user:
            return f"The user already has {settings.schedule_max_per_user} scheduled tasks. Ask them to delete one first."
        workspace_id = None
        try:   # a task is tied to the workspace of this chat, if the user may chat in it
            workspace_id = authz.require_workspace(ctx.user, ctx.workspace_id, "chat").workspace_id
        except (LookupError, PermissionError):
            workspace_id = None
        task = await asyncio.to_thread(
            repo.create_task, ctx.user, workspace_id=workspace_id, title=title, instruction=instruction,
            recurrence=rec, timezone=tz, anchor_at=anchor, mode="auto" if workspace_id else "general",
            document_ids=ctx.document_ids if workspace_id else [], language=None,
        )
    except schedule_service.ScheduleError as exc:
        return f"The task was NOT scheduled: {exc}"
    authz.audit(ctx.user, "schedule.created", workspace_id, "scheduled_task", task["id"], {"recurrence": rec})
    return (
        f'Scheduled "{title}" {schedule_service.describe(rec, anchor, tz)}. Task id: {task["id"]}. '
        "Any email or calendar event it prepares will wait for the user's approval, unless the user turns on "
        "auto-approve for this task themselves in the Scheduled tasks page. Do not promise that anything is sent automatically."
    )


@skill("list_scheduled_tasks", "List the user's scheduled tasks with their next run time and status.", NoArgs, permission="schedule")
async def list_scheduled_tasks(ctx, args):
    if not _only_chat(ctx):
        return NOT_HERE
    tasks = await asyncio.to_thread(repo.list_tasks, ctx.user.id)
    if not tasks:
        return "The user has no scheduled tasks."
    return "\n".join(
        f'- {t["title"]} [{t["status"]}] {schedule_service.describe(t["recurrence"], t["anchor_at"], t["timezone"])}; '
        f'next run: {schedule_service.local_text(t["next_run_at"], t["timezone"])}; id: {t["id"]}'
        for t in tasks
    )


@skill("cancel_scheduled_task", "Cancel (delete) one of the user's scheduled tasks.", TaskIdArgs, permission="schedule")
async def cancel_scheduled_task(ctx, args):
    if not _only_chat(ctx):
        return NOT_HERE
    if ctx.source == "scheduled":
        return "A scheduled task cannot cancel tasks."
    try:
        await asyncio.to_thread(repo.delete_task, ctx.user.id, args.task_id)
    except LookupError:
        return "No scheduled task with that id was found."
    authz.audit(ctx.user, "schedule.deleted", None, "scheduled_task", args.task_id)
    return "The scheduled task was cancelled."


# ---- email and calendar ----------------------------------------------------------------------


async def _propose(ctx, kind: str, payload: dict, done_word: str) -> str:
    if not _only_chat(ctx):
        return NOT_HERE
    try:
        outcome = await action_service.propose(ctx, kind, payload)
    except (action_service.ActionError, schedule_service.ScheduleError) as exc:
        return f"NOT prepared: {exc}"
    action = outcome["action"]
    ctx.actions.append({
        "id": action["id"], "kind": action["kind"], "status": action["status"],
        "summary": action["summary"], "payload": action["payload"],
    })
    if action["status"] == "executed":
        return f"{done_word}: {action['summary']}. (The user had switched on auto-approve for this task.)"
    if action["status"] == "failed":
        return f"FAILED, nothing was sent or created: {action['error']}"
    return (
        f"PREPARED, NOT YET {done_word}: {action['summary']}. It is waiting for the user's approval and is shown "
        "to them under your message with Approve and Reject buttons. Do NOT say it was sent or created; "
        "tell the user to review it and approve it."
    )


@skill(
    "send_email",
    "Prepare an email from the user's own Google account. It is NOT sent until the user approves it.",
    EmailArgs,
    permission="schedule",
)
async def send_email(ctx, args):
    return await _propose(ctx, "send_email", args.model_dump(), "SENT")


@skill(
    "create_calendar_event",
    "Prepare a Google Calendar event (optionally with guests). It is NOT created until the user approves it.",
    EventArgs,
    permission="schedule",
)
async def create_calendar_event(ctx, args):
    return await _propose(ctx, "create_event", args.model_dump(), "CREATED")


@skill(
    "list_calendar_events",
    "Read the user's Google Calendar for a time window (read-only), for example 'what is on my calendar tomorrow'.",
    ListEventsArgs,
    permission="schedule",
)
async def list_calendar_events(ctx, args):
    if not _only_chat(ctx):
        return NOT_HERE
    try:
        tz = schedule_service.get_zone(args.timezone)
        start = schedule_service.parse_local(args.start, tz) if args.start else datetime.now(timezone.utc)
        end = schedule_service.parse_local(args.end, tz) if args.end else start + timedelta(days=7)
        events = await google_service.list_events(ctx.user.id, start, end)
    except (google_service.GoogleError, schedule_service.ScheduleError) as exc:
        return f"The calendar could not be read: {exc}"
    if not events:
        return "There are no events in that window."
    return "\n".join(f"- {e['start']} to {e['end']}: {e['title']}" + (f" ({e['location']})" if e["location"] else "") for e in events)