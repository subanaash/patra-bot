"""The specialist sub-agents.

Each specialist is its own small LangGraph (think -> tools -> think ...) with its own tools and prompt.
The supervisor gives it a task; it works until it can write a short report, then hands that back.
"""
import logging
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from app.agent.harness import prompts
from app.agent.harness.state import AgentState
from app.agent.harness.utils import internal, last_question, text
from app.core.config import settings
from app.core.prompt_guard import RunGuard

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Specialist:
    name: str
    description: str          # shown to the supervisor so it knows when to call this specialist
    skills: tuple[str, ...]   # the skills (tools) this specialist may use
    focus: str                # extra instruction in the specialist's own prompt


SPECIALISTS: dict[str, Specialist] = {
    "documents": Specialist(
        "documents",
        "Finds and reads information inside uploaded documents: search, read, summarize, compare.",
        ("list_documents", "search_documents", "read_document", "summarize_document", "compare_documents"),
        "For a specific question call search_documents. For a summary or key points call summarize_document. "
        "Call list_documents when you need a document id.",
    ),
    "data": Specialist(
        "data",
        "Answers numeric questions about spreadsheets (totals, counts, averages, rankings) and extracts tables from documents.",
        ("query_spreadsheet", "extract_table"),
        "For numbers in spreadsheets call query_spreadsheet. To pull a table out of a document call extract_table "
        "and use the columns the task asks for.",    
    ),
        "creative": Specialist(
        "creative",
        "Creates images: pictures, illustrations, logos, posters, photos and artwork from a text description.",
        ("generate_image",),
        "Call generate_image ONCE with a detailed English description (subject, style, colors, lighting, composition). "
        "If the user wants text written inside the image, include that exact text. "
        "Pick the aspect ratio that fits (1:1 default, 16:9 for banners and wallpapers, 9:16 for phone posters). "
        "Only make more than one image if the user clearly asked for several different ones. "
        "Then report in one sentence what was created, or why it failed.",
    ),
        "gallery": Specialist(
        "gallery",
        "Looks at images already in the user's Images library (uploaded or generated) when they are referred to by file name, e.g. image2.png.",
        ("list_images", "view_image"),
        "If the user names a file, call view_image with that name and their question. If they describe an image without a name, "
        "call list_images first, then view_image. Report what the image shows, or that it was not found.",
    ),
        "automation": Specialist(
        "automation",
        "Schedules tasks to run automatically later, prepares emails and Google Calendar events for the user to "
        "approve, and reads the user's calendar.",
        (
            "schedule_task", "list_scheduled_tasks", "cancel_scheduled_task",
            "send_email", "create_calendar_event", "list_calendar_events",
        ),
        "To schedule something call schedule_task: turn the user's words into a first run time using the current date "
        "and time you were given, and write a complete self-contained instruction (it will run later without this chat). "
        "To email someone call send_email with the finished text; 'email me' means the user's own address. "
        "To add a meeting or reminder to the calendar call create_calendar_event. To check the calendar call "
        "list_calendar_events. Emails and events are only PREPARED and wait for the user's approval: report them as "
        "'prepared, waiting for approval', never as sent or created, unless a tool result says SENT or CREATED. "
        "If a tool says Google is not connected, report that clearly. Ask nothing: if a detail is missing, say what is missing.",
    ),
    "reports": Specialist(
        "reports",
        "Writes and saves reports, and translates text.",
        ("save_report", "translate_text"),
        "To save a report, write the full report in Markdown from the findings you were given, then call save_report. "
        "To translate, call translate_text.",
    ),
}


class WorkerState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


def _build_worker(llm, tools: list, system: str):
    """One specialist's own graph: think, run tools, think again, until it has a report."""
    model = llm.bind_tools(tools)

    async def think(state: WorkerState) -> dict:
        messages = state["messages"]
        rounds = sum(1 for m in messages if isinstance(m, AIMessage) and m.tool_calls)
        if rounds < settings.agent_max_tool_rounds:
            reply = await model.ainvoke([SystemMessage(content=system), *messages])
        else:  # out of rounds: force a report from what was already found
            reply = await llm.ainvoke([SystemMessage(content=system), *messages, internal(prompts.FORCE_FINAL)])
        return {"messages": [reply]}

    def after_think(state: WorkerState) -> str:
        return "tools" if getattr(state["messages"][-1], "tool_calls", None) else END

    graph = StateGraph(WorkerState)
    graph.add_node("think", think)
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_edge(START, "think")
    graph.add_conditional_edges("think", after_think, {"tools": "tools", END: END})
    graph.add_edge("tools", "think")
    return graph.compile()


def _node(spec: Specialist, worker, clean, guard: RunGuard):
    """Wraps a specialist's graph as one node of the supervisor's graph."""

    async def run(state: AgentState) -> dict:
        brief = f"User request: {last_question(state['messages'])}\n\nYour task: {state['task']}"
        if state["reports"]:
            earlier = "\n\n".join(
                f"[{r['agent']}] " + guard.untrusted(r["result"][:3000], f"report:{r['agent']}", mark=False)
                for r in state["reports"]
            )
            brief += f"\n\nFindings from other specialists:\n{earlier}"
        used: list[str] = []
        try:
            out = await worker.ainvoke({"messages": [HumanMessage(content=brief)]}, {"recursion_limit": 25})
            messages = out["messages"]
            used = [c["name"] for m in messages if isinstance(m, AIMessage) for c in (m.tool_calls or [])]
            final = next(
                (text(m.content) for m in reversed(messages) if isinstance(m, AIMessage) and not m.tool_calls and text(m.content)),
                "",
            )
            result = clean(final) or "\n".join(
                text(m.content)[:1500] for m in messages if isinstance(m, ToolMessage)
            ) or "The specialist found nothing."
        except Exception as exc:
            logger.exception("Specialist %s failed", spec.name)
            result = f"The {spec.name} specialist failed: {exc}"

        tools_used = f" (tools: {', '.join(used)})" if used else ""
        return {
            "reports": state["reports"] + [{"agent": spec.name, "task": state["task"], "result": result}],
            "delegations": state["delegations"] + 1,
            "trace": state["trace"] + [f"{spec.name} done{tools_used}"],
        }

    return run


def build_team(llm, tools: list, org: dict, user, document_ids: list[str], clean=lambda t: t, guard: RunGuard | None = None) -> dict:
    """{name: (Specialist, node)} for every specialist that has at least one tool available to this user."""
    guard = guard or RunGuard()
    by_name = {t.name: t for t in tools}
    team = {}
    for name, spec in SPECIALISTS.items():
        own = [by_name[s] for s in spec.skills if s in by_name]
        if not own:  # the organization or the user's role does not allow any of its skills
            continue
        worker = _build_worker(llm, own, prompts.specialist_prompt(spec, org, user, document_ids) + guard.specialist_rules())
        team[name] = (spec, _node(spec, worker, clean, guard))
    return team