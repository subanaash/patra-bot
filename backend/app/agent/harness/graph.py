"""Wires the supervisor and its specialist team together.

    START -> supervisor -+-> documents_agent -+
                         +-> data_agent ------+
                         +-> creative_agent --+-> supervisor   (delegate, collect findings, repeat)
                         +-> reports_agent ---+
                         |
                         +-> respond -> reflect -+-> finish -> END   (answer approved)
                                                 +-> supervisor      (reviewer sent it back)

Each *_agent node is a specialist: its own LangGraph with its own tools (see specialists.py).
The conversation itself is not stored in the server's memory: the client sends the chat history with every
request (see runner.py), so the server keeps no per-chat state and cannot leak memory over time.
"""
from langgraph.graph import END, START, StateGraph

from app.agent.harness.nodes import INTERNAL_SPECIALISTS, build_nodes
from app.agent.harness.prompts import system_prompt
from app.agent.harness.specialists import build_team
from app.agent.harness.state import AgentState


def build_graph(llm, tools: list, org: dict, user, document_ids: list[str], clean=lambda t: t, language: str = "auto", ctx=None):
    """Compiles the agent for one request. `tools` are already bound to the user's context.
    `ctx` (the SkillContext) carries the prompt-injection guard shared by every agent of this run."""
    guard = ctx.guard if ctx is not None else None
    team = build_team(llm, tools, org, user, document_ids, clean, guard=guard)
    data_access = any(name in team for name in INTERNAL_SPECIALISTS)
    supervisor, respond, reflect, finish = build_nodes(
        llm, {name: spec for name, (spec, _) in team.items()},
        system_prompt(org, user, document_ids, language, data_access), clean, language, guard,
    )

    graph = StateGraph(AgentState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("respond", respond)
    graph.add_node("reflect", reflect)
    graph.add_node("finish", finish)

    for name, (_, node) in team.items():
        graph.add_node(f"{name}_agent", node)   # (node names must differ from state keys, hence the suffix)
        graph.add_edge(f"{name}_agent", "supervisor")

    routes = {"respond": "respond", **{name: f"{name}_agent" for name in team}}
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", lambda state: state["next"], routes)
    graph.add_edge("respond", "reflect")
    graph.add_conditional_edges(
        "reflect", lambda state: "finish" if state["approved"] else "supervisor",
        {"finish": "finish", "supervisor": "supervisor"},
    )
    graph.add_edge("finish", END)
    return graph.compile()