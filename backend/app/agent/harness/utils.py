"""Small helpers for working with chat messages."""
from langchain_core.messages import HumanMessage


def text(content) -> str:
    """Message content as plain text (Gemini sometimes returns a list of blocks)."""
    if isinstance(content, list):
        content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return content or ""


def internal(note: str) -> HumanMessage:
    """A message the agent writes to itself. It is not a real user turn."""
    return HumanMessage(content=note, additional_kwargs={"internal": True})


def turn_start(messages: list) -> int:
    """Index of the user's latest real message."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, HumanMessage) and not m.additional_kwargs.get("internal"):
            return i
    return 0


def last_question(messages: list) -> str:
    return text(messages[turn_start(messages)].content)


def window(messages: list, size: int) -> list:
    """The last `size` messages, never starting in the middle of a tool call."""
    recent = messages[-size:]
    while recent and not isinstance(recent[0], HumanMessage):
        recent = recent[1:]
    return recent or messages[turn_start(messages):]