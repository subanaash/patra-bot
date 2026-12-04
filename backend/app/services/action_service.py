"""Emails and calendar events the AI prepares.

THE RULE: the AI never sends or creates anything by itself. It PREPARES an action (a row in agent_actions) and
the owner approves it. The only exception is a scheduled task whose owner has switched on auto-approve, and then
only when every recipient is the owner or on the task's allowed list. Everything else waits for a person.

Three kinds of action:
  send_email, create_event   prepared by their own skills (see agent/skills/automation.py)
  tool_call                  ANY tool whose policy is "ask" (see agent/harness/permissions.py). The call is saved as
                             {tool, args}; when the owner approves it, it runs through the same permission gate as
                             a normal call (registry.run_skill), so a rule that changed in the meantime still applies.
"""
import asyncio
import logging
import re
from datetime import timedelta

from app.core import authz, output_guard
from app.core.config import settings
from app.core.security import principal_by_id
from app.repositories import schedules as repo
from app.services import google_service, schedule_service

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")
FOOTER = "\n\n--\nPrepared by Patra Bot and sent with {name}'s approval."


class ActionError(Exception):
    """A problem the user can be told about as is."""


# ---- cleaning what the AI wrote ----------------------------------------------------------------


def _addresses(value, label: str) -> list[str]:
    if isinstance(value, str):
        value = [v for v in re.split(r"[,;\s]+", value) if v]
    out: list[str] = []
    for item in value or []:
        addr = str(item).strip().lower()
        if not EMAIL_RE.match(addr) or len(addr) > 254:
            raise ActionError(f"'{item}' is not a valid email address.")
        if addr not in out:
            out.append(addr)
    return out


def clean_email(payload: dict) -> dict:
    to = _addresses(payload.get("to"), "to")
    cc = [a for a in _addresses(payload.get("cc"), "cc") if a not in to]
    if not to:
        raise ActionError("An email needs at least one recipient.")
    if len(to) + len(cc) > settings.email_max_recipients:
        raise ActionError(f"An email can have at most {settings.email_max_recipients} recipients.")
    subject = str(payload.get("subject") or "").strip()
    body = str(payload.get("body") or "").strip()
    if not subject or len(subject) > 200 or "\n" in subject or "\r" in subject:
        raise ActionError("The subject must be one line, up to 200 characters.")
    if not body or len(body) > 20000:
        raise ActionError("The email body must not be empty or longer than 20,000 characters.")
    return {"to": to, "cc": cc, "subject": subject, "body": body}


def clean_event(payload: dict) -> dict:
    title = str(payload.get("title") or "").strip()
    if not title or len(title) > 200:
        raise ActionError("An event needs a title (up to 200 characters).")
    tz = schedule_service.get_zone(payload.get("timezone"))
    start = schedule_service.parse_naive(payload.get("start"))
    end_raw = payload.get("end")
    if end_raw:
        end = schedule_service.parse_naive(end_raw)
    else:
        minutes = int(payload.get("duration_minutes") or 30)
        end = start + timedelta(minutes=min(max(minutes, 5), 24 * 60))
    if end <= start:
        raise ActionError("The event must end after it starts.")
    attendees = _addresses(payload.get("attendees"), "attendees")
    if len(attendees) > 20:
        raise ActionError("An event can have at most 20 guests.")
    return {
        "title": title, "timezone": tz.key,
        "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
        "attendees": attendees,
        "description": str(payload.get("description") or "").strip()[:4000],
        "location": str(payload.get("location") or "").strip()[:200],
    }


def _summary(kind: str, p: dict) -> str:
    if kind == "send_email":
        return f"Email to {', '.join(p['to'])}: {p['subject']}"
    when = p["start"].replace("T", " ")
    guests = f" with {', '.join(p['attendees'])}" if p["attendees"] else ""
    return f"Calendar event: {p['title']} on {when} ({p['timezone']}){guests}"


def public(action: dict) -> dict:
    """What the API and the chat show about an action."""
    return {
        "id": action["id"], "kind": action["kind"], "tool": (action["payload"] or {}).get("tool"),
        "status": action["status"], "summary": action["summary"],
        "payload": action["payload"], "auto_approved": action["auto_approved"], "error": action["error"],
        "result": action["result"], "created_at": action["created_at"], "expires_at": action["expires_at"],
        "task_id": action["task_id"],
    }


# ---- who may be contacted without asking -----------------------------------------------------


def _auto_ok(owner_email: str, google_email: str, allowed: list[str], addresses: list[str]) -> bool:
    safe = {owner_email.lower(), google_email.lower()}
    extra = [a.lower() for a in allowed or []]
    for addr in addresses:
        addr = addr.lower()
        if addr in safe or addr in extra or any(e.startswith("@") and addr.endswith(e) for e in extra):
            continue
        return False
    return True


# ---- propose / approve / execute -------------------------------------------------------------


async def propose(ctx, kind: str, payload: dict) -> dict:
    """Called by the AI's skills. Returns {action, executed} and never sends without the rules above."""
    connection = await asyncio.to_thread(repo.get_connection, ctx.user.id)
    if not connection:
        raise ActionError("The user has not connected a Google account yet. Tell them to connect it first "
                          "(Settings > Integrations > Connect Google). Nothing was prepared.")
    need = google_service.SCOPE_EMAIL if kind == "send_email" else google_service.SCOPE_CALENDAR
    if need not in connection["scopes"].split():
        raise ActionError("The user's Google connection does not allow this. Tell them to disconnect and connect "
                          "Google again, ticking every permission.")

    payload = clean_email(payload) if kind == "send_email" else clean_event(payload)
    problem = output_guard.check_outbound(
        {k: v for k, v in payload.items() if k in ("subject", "body", "title", "description", "location")}, ctx.guard
    )
    if problem:
        authz.audit(ctx.user, "security.output_blocked", ctx.workspace_id if _is_uuid(ctx.workspace_id) else None,
                    "agent_run", ctx.run_id, {"kind": kind})
        raise ActionError(problem)
    if kind == "send_email":
        sent = sum(1 for a in ctx.actions if a["kind"] == "send_email")
        if sent >= settings.email_max_per_run:
            raise ActionError(f"At most {settings.email_max_per_run} emails can be prepared in one run.")
        payload["body"] += FOOTER.format(name=ctx.user.name)

    task = ctx.task
    auto = bool(
        task and task.auto_approve
        and _auto_ok(ctx.user.email, connection["google_email"], task.allowed_recipients,
                     payload["to"] + payload["cc"] if kind == "send_email" else payload["attendees"])
    )
    action = await asyncio.to_thread(
        repo.create_action, ctx.user, kind=kind, payload=payload, summary=_summary(kind, payload),
        status="approved" if auto else "pending", auto_approved=auto,
        task_id=task.task_id if task else None, run_id=ctx.run_id,
        workspace_id=ctx.workspace_id if _is_uuid(ctx.workspace_id) else None,
    )
    authz.audit(ctx.user, "action.prepared", action["workspace_id"], "agent_action", action["id"],
                {"kind": kind, "auto": auto, "task_id": action["task_id"]})
    if auto:
        action = await execute(action)
    return {"action": action, "executed": action["status"] == "executed"}


def _is_uuid(value) -> bool:
    try:
        authz.as_uuid(value)
        return True
    except LookupError:
        return False


async def _execute_tool(action: dict) -> dict:
    """Runs an approved tool_call as its owner. Everything is checked again, because time has passed."""
    from app.agent.harness import registry   # imported here: the registry must not import this module
    import app.agent.skills  # noqa: F401  (makes sure every skill is registered)
    from app.agent.harness.context import SkillContext

    payload = action["payload"] or {}
    sk = registry.SKILLS.get(payload.get("tool"))
    if not sk:
        raise ActionError("This tool no longer exists.")
    user = await asyncio.to_thread(principal_by_id, action["user_id"])
    if not user or user.organization_id != action["organization_id"]:
        raise ActionError("The account that asked for this is no longer active.")
    workspace_id = payload.get("workspace_id") or ""
    if workspace_id:
        try:
            await asyncio.to_thread(authz.require_workspace, user, workspace_id, "chat")
        except (authz.NotFound, authz.Forbidden):
            raise ActionError("You no longer have access to the workspace this was asked in.")

    ctx = SkillContext(
        user, workspace_id, list(payload.get("document_ids") or []), action["run_id"],
        source=payload.get("source") or "chat",
    )
    output, status = await registry.run_skill(sk, ctx, dict(payload.get("args") or {}), approved=True)
    if status != "ok":
        raise ActionError(output)
    return {"output": output[:4000]}


async def execute(action: dict) -> dict:
    """Runs an APPROVED action and records the outcome. Never raises."""
    try:
        if action["kind"] == "send_email":
            clean = clean_email(action["payload"])
            result = await google_service.send_email(action["user_id"], **clean)
        elif action["kind"] == "tool_call":
            result = await _execute_tool(action)
        else:
            result = await google_service.create_event(action["user_id"], clean_event(action["payload"]))
        done = await asyncio.to_thread(repo.finish_action, action["id"], "executed", result, None)
    except (google_service.GoogleError, ActionError, schedule_service.ScheduleError) as exc:
        done = await asyncio.to_thread(repo.finish_action, action["id"], "failed", None, str(exc)[:500])
    except Exception:
        logger.exception("Action %s crashed", action["id"])
        done = await asyncio.to_thread(repo.finish_action, action["id"], "failed", None, "Unexpected error.")
    authz.audit(None, "action." + done["status"], done["workspace_id"], "agent_action", done["id"],
                {"kind": done["kind"], "user_id": done["user_id"], "auto": done["auto_approved"]},
                organization_id=done["organization_id"])
    return done


async def approve(user, action_id: str) -> dict:
    claimed = await asyncio.to_thread(repo.claim_action, user.id, action_id)
    if not claimed:
        current = await asyncio.to_thread(repo.get_action, user.id, action_id)   # 404 if it is not yours
        word = "has expired" if current["status"] == "pending" else f"is already {current['status']}"
        raise ActionError(f"This action {word}.")
    return await execute(claimed)


async def reject(user, action_id: str) -> dict:
    row = await asyncio.to_thread(repo.reject_action, user.id, action_id)
    if not row:
        current = await asyncio.to_thread(repo.get_action, user.id, action_id)
        raise ActionError(f"This action is already {current['status']}.")
    authz.audit(user, "action.rejected", row["workspace_id"], "agent_action", row["id"], {"kind": row["kind"]})
    return row