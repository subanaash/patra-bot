"""The supervisor's steps: supervisor (decides), respond (writes), reflect (reviews), finish (saves the answer)."""
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agent.harness import prompts
from app.agent.harness.specialists import Specialist
from app.agent.harness.state import AgentState, Route, Verdict
from app.agent.harness.utils import last_question, text, turn_start, window
from app.core.config import settings
from app.core.prompt_guard import RunGuard

logger = logging.getLogger(__name__)

# Specialists that read the organization's own information.
INTERNAL_SPECIALISTS = ("documents", "data")


def _findings(reports: list[dict], guard: RunGuard, limit: int = 3000) -> str:
    """The specialists' reports. They are summaries of documents and data, so they are untrusted DATA too."""
    return "\n\n".join(
        f"[{r['agent']}] Task: {r['task']}\n" + guard.untrusted(r["result"][:limit], f"report:{r['agent']}", mark=False)
        for r in reports
    )


def _has_images(message) -> bool:
    """True when the user's message carries attached pictures."""
    content = getattr(message, "content", None)
    return isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in content)


def _kind(value: str) -> str:
    return "internal" if str(value or "").strip().lower().startswith("int") else "general"


def build_nodes(llm, team: dict[str, Specialist], system: str, clean=lambda t: t, language: str = "auto", guard: RunGuard | None = None):
    """Returns (supervisor, respond, reflect, finish) node functions for this request."""
    guard = guard or RunGuard()
    team_summary = "\n".join(f"- {s.name}: {s.description}" for s in team.values())
    internal_team = [n for n in INTERNAL_SPECIALISTS if n in team]

    async def supervisor(state: AgentState) -> dict:
        # No specialists, or the budget is used up: write the answer.
        if not team or state["delegations"] >= settings.agent_max_delegations:
            return {"next": "respond"}

        messages = state["messages"]
        question = last_question(messages)
        start = turn_start(messages)
        recent = "\n".join(
            f"{'User' if isinstance(m, HumanMessage) else 'Assistant'}: {text(m.content)[:300]}"
            for m in messages[max(0, start - 4): start]
            if isinstance(m, (HumanMessage, AIMessage)) and text(m.content)
        )
        body = (
            f"Recent chat:\n{recent or '(none)'}\n\nUser request: {question}\n\n"
            f"FINDINGS SO FAR:\n{_findings(state['reports'], guard) or '(none)'}\n\n"
            f"Calls left: {settings.agent_max_delegations - state['delegations']}"
        )
        if state["feedback"]:
            body += f"\n\nA reviewer rejected the last draft: {state['feedback']}"
        if _has_images(messages[start]):
            body += (
                "\n\nThe user's message includes attached picture(s). You cannot see them, but the answering step can. "
                "If the request is about the picture itself (what is it, identify it, describe it, read or translate "
                "the text in it, explain it), classify it as general and choose respond now."
            )   

        try:
            route = await llm.with_structured_output(Route).ainvoke(
                [
                    SystemMessage(content=prompts.SUPERVISOR.format(team=team_summary) + guard.supervisor_rules()),
                    HumanMessage(content=body),
                ]
            )
        except Exception:
            logger.exception("Supervisor failed")
            route = None

        kind = state["kind"] or "general"
        if route is None:
            # Could not decide. Look in the documents first (safe: never guess about the organization),
            # or answer if we already have findings.
            agent = "respond" if state["reports"] else (internal_team[0] if internal_team else "respond")
            task = question
            kind = "internal" if agent != "respond" else kind
        else:
            kind = _kind(route.kind) if not state["kind"] else state["kind"]
            agent = route.agent.strip().lower()
            task = route.task.strip() or question
            if agent not in team:
                agent = "respond"

        # Guard: an internal question must never be answered before the organization's data was searched.
        if kind == "internal" and agent == "respond" and not state["reports"] and internal_team:
            agent, task = internal_team[0], question

        note = f"supervisor ({kind}) -> {agent}: {task[:100]}" if agent != "respond" else f"supervisor ({kind}) -> respond"
        return {"next": agent, "task": task, "kind": kind, "trace": state["trace"] + [note]}

    async def respond(state: AgentState) -> dict:
        prompt = system
        kind = state["kind"]
        if kind == "internal":
            prompt += prompts.KIND_INTERNAL
        elif kind == "general":
            prompt += prompts.KIND_GENERAL
        if state["reports"]:
            prompt += prompts.FINDINGS_NOTE.format(findings=_findings(state["reports"], guard))
        elif kind == "internal":
            prompt += prompts.NO_FINDINGS_NOTE
        prompt += guard.responder_rules()   # after the data, so the last thing the model reads is our rule
        if state["feedback"]:
            prompt += prompts.REVISE_NOTE.format(note=state["feedback"])
        prompt += prompts.language_reminder(language)  # last, because models follow the last instruction best
        reply = await llm.ainvoke(
            [SystemMessage(content=prompt), *window(state["messages"], settings.agent_history_window)]
        )
        return {"draft": clean(text(reply.content))}

    async def reflect(state: AgentState) -> dict:
        draft = state["draft"]
        # Only answers about the organization's own data need a review. General answers and
        # image requests skip it (faster and cheaper).
        needs_review = state["kind"] == "internal" or any(r["agent"] in INTERNAL_SPECIALISTS for r in state["reports"])
        if (
            not settings.agent_reflection
            or not needs_review
            or not draft
            or state["revisions"] >= settings.agent_max_revisions
        ):
            return {"approved": True}

        body = (
            f"USER QUESTION:\n{last_question(state['messages'])}\n\n"
            f"FINDINGS:\n{_findings(state['reports'], guard)[:9000] or '(none: nothing was searched or found)'}\n\n"
            f"DRAFT ANSWER:\n{draft}"
        )
        try:
            verdict = await llm.with_structured_output(Verdict).ainvoke(
                [SystemMessage(content=prompts.critic_prompt(language) + guard.critic_rules()), HumanMessage(content=body)]
            )
        except Exception:
            logger.exception("Reflection failed, approving the draft")
            return {"approved": True}

        if verdict is None or verdict.ok:
            return {"approved": True, "trace": state["trace"] + ["review: approved"]}
        note = verdict.feedback.strip() or "The draft needs improvement."
        return {
            "approved": False,
            "revisions": state["revisions"] + 1,
            "feedback": note,
            "draft": "",
            "trace": state["trace"] + [f"review: revise ({note[:120]})"],
        }

    async def finish(state: AgentState) -> dict:
        """Only an approved answer enters the conversation memory."""
        return {"messages": [AIMessage(content=state["draft"])]} if state["draft"] else {}

    return supervisor, respond, reflect, finish