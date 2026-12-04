"""Shared state and structured outputs of the agent graph."""
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


class AgentState(TypedDict):
    # The conversation only: the user's messages and the final answers. Memory stays small and clean.
    messages: Annotated[list[AnyMessage], add_messages]
    reports: list[dict]   # what the specialists found this turn: {agent, task, result}
    kind: str             # "general" (any topic) or "internal" (needs the organization's own data); set by the supervisor
    next: str             # the supervisor's decision: a specialist name or "respond"
    task: str             # the task the supervisor gave to that specialist
    delegations: int      # how many times a specialist has been called this turn
    draft: str            # the answer being reviewed
    feedback: str         # the reviewer's complaint, when the draft was sent back
    revisions: int
    approved: bool
    trace: list[str]


class Route(BaseModel):
    kind: str = Field(
        default="general",
        description=(
            "'general' when the request can be handled with general knowledge or skill (any topic, code, writing, "
            "math, translation, ideas, images). 'internal' when it needs the organization's own information "
            "(its documents, spreadsheets, uploaded files, or 'my/our department, company, sales, policies, people')."
        ),
    )
    agent: str = Field(description="Name of the specialist to call next, or 'respond' to write the final answer.")
    task: str = Field(default="", description="A clear, self-contained task for the specialist. Empty when responding.")


class Verdict(BaseModel):
    ok: bool = Field(description="True when the draft answer is correct, grounded and complete.")
    feedback: str = Field(default="", description="When not ok: what is wrong and how to fix it, in one or two sentences.")