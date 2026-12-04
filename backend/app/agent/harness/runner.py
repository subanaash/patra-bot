"""Entry point: runs the agent for one user message."""
import asyncio
import base64
import logging

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphRecursionError

import app.agent.skills  # noqa: F401  (registers every skill)
from app.agent.harness.context import ScheduledInfo, SkillContext
from app.agent.harness.graph import build_graph
from app.agent.harness.organization import get_organization
from app.agent.harness.registry import build_tools
from app.agent.harness.utils import text, turn_start
from app.core import authz, output_guard, prompt_guard
from app.core.config import settings
from app.core.llm import llm
from app.repositories import images as images_repo
from app.services import ai_service

logger = logging.getLogger(__name__)

# In "general" mode (the "Search my documents" switch is off, or the workspace has no documents)
# the bot is still a full assistant: it just cannot read the organization's documents or data.
GENERAL_MODE_SKILLS = {
    "generate_image", "translate_text",
    # scheduling, email and calendar work without the organization's documents
    "schedule_task", "list_scheduled_tasks", "cancel_scheduled_task",
    "send_email", "create_calendar_event", "list_calendar_events",
}

_HISTORY_CHARS = 6000   # per message sent back to the model (long code answers stay readable)
_IMAGE_BYTES_BUDGET = 12 * 1024 * 1024   # the model accepts about 20 MB per request, and base64 adds a third


def _image_parts(rows) -> list[dict]:
    """Pictures the user attached, in the format the model reads (skips what would not fit in one request)."""
    parts, used = [], 0
    for r in rows:
        data = bytes(r["data"])
        if used + len(data) > _IMAGE_BYTES_BUDGET:
            continue
        used += len(data)
        b64 = base64.b64encode(data).decode()
        parts.append({"type": "image_url", "image_url": {"url": f"data:{r['mime']};base64,{b64}"}})
    return parts


def _history_messages(history, message: str, image_parts=None) -> list:
    messages = []
    for m in (history or [])[-settings.agent_history_messages:]:
        content = str(m.get("content", "")).strip()[:_HISTORY_CHARS]
        if content:
            messages.append((HumanMessage if m.get("role") == "user" else AIMessage)(content=content))
    while messages and isinstance(messages[0], AIMessage):
        messages.pop(0)
    # the page sends the new question inside the history too: do not show it twice
    if messages and isinstance(messages[-1], HumanMessage) and messages[-1].content.strip() == message.strip():
        messages.pop()
    # the question, together with the pictures the user attached (the model looks at them directly)
    if image_parts:
        messages.append(HumanMessage(content=[{"type": "text", "text": message}, *image_parts]))
    else:
        messages.append(HumanMessage(content=message))
    return messages


async def run_agent(
    user, message, history, workspace_id, document_ids, mode, run_id,
    conversation_id=None, language="auto", image_document_ids=None, scheduled: ScheduledInfo | None = None,
) -> dict:
    org = await asyncio.to_thread(get_organization, user.organization_id)
    ctx = SkillContext(
        user, workspace_id, document_ids, run_id,
        source="scheduled" if scheduled else "chat", task=scheduled,
    )

    # Prompt-injection protection: clean what the browser sent, remember what the USER typed (so tools can tell
    # the user's e-mail addresses from addresses found in documents), and report direct attempts.
    guard = ctx.guard
    message = prompt_guard.clean_input(message)
    history = prompt_guard.clean_history(history)
    guard.set_user_text(message, history)
    if scheduled:
        guard.trusted_recipients = list(scheduled.allowed_recipients)
    guard.check_user_message(message)
    allowed = org["skills"] if org["skills"] is not None else "all"
    tools = build_tools(ctx, allowed)
    if mode == "general":
        tools = [t for t in tools if t.name in GENERAL_MODE_SKILLS]
    if not settings.image_enabled:
        tools = [t for t in tools if t.name != "generate_image"]

    rows = await asyncio.to_thread(images_repo.get_uploads_for_documents, user, image_document_ids or [])
    parts = _image_parts(rows)

    graph = build_graph(llm, tools, org, user, document_ids, clean=ai_service.clean, language=language, ctx=ctx)
    initial = {
        "messages": _history_messages(history, message, parts),
        "reports": [], "kind": "", "next": "", "task": "", "delegations": 0,
        "draft": "", "feedback": "", "revisions": 0, "approved": False, "trace": [],
    }

    state = initial
    try:
        async for state in graph.astream(initial, {"recursion_limit": 40}, stream_mode="values"):
            pass  # `state` ends as the final state of the run
    except GraphRecursionError:
        logger.warning("Agent hit the step limit")

    # only an answer written for THIS question counts (never an older one from the chat history)
    fresh = state["messages"][turn_start(state["messages"]) + 1:]
    reply = next(
        (m for m in reversed(fresh) if isinstance(m, AIMessage) and not m.tool_calls and text(m.content)),
        None,
    )
    answer = text(reply.content) if reply else "I could not produce an answer. Please try again."
    if ctx.report:  # a saved report is shown in full, not just announced
        answer = f"{answer}\n\n---\n\n{ctx.report}"

    # FIX: this must run on every answer, not only when a report exists
    answer, issues = prompt_guard.finalize_answer(answer, guard)   # no leaked prompt, no images / HTML that carry data out
    if (guard.events or issues) and settings.injection_audit:
        await asyncio.to_thread(
            authz.audit, user, "security.prompt_injection", workspace_id or None, "agent_run", run_id,
            {"signals": guard.events, "output_issues": issues, "tainted": guard.tainted, "source": ctx.source},
        )

    # Output validation + sensitive-data detection: the answer, and the table / images that go with it.
    checked = output_guard.check_answer(answer, guard)
    table, table_report = output_guard.check_table(ctx.table, guard)
    images, image_issues = output_guard.check_images(ctx.images)
    answer = checked.text
    findings = {
        "answer": checked.detail(),
        "table": table_report.detail(),
        "images": image_issues,
    }
    if (checked.significant or table_report.significant or image_issues) and settings.output_audit:
        await asyncio.to_thread(
            authz.audit, user, "security.output_flagged", workspace_id or None, "agent_run", run_id,
            {**findings, "source": ctx.source},   # kinds and counts only, never the values
        )
    return {
        "text": answer,
        "table": table,
        "images": images,
        "actions": ctx.actions,   # emails / events prepared this turn, waiting for approval
        "used": ctx.used,
        "trace": state.get("trace", []),
    }