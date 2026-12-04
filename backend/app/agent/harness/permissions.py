"""Tool execution permissions: who may run which tool, and which tool runs need a person's approval.

Four checks run, in this order, every time a tool is about to run (see registry.run_skill):
  1. Organization skill list (organizations.skills): a tool that is not listed does not exist for anyone.
  2. Account role (security.PERMISSIONS): a role without the tool's permission cannot use it.
  3. Tool policy (this file), chosen per organization by an admin:
        allow  the tool runs at once
        ask    the tool does NOT run; the call is saved as a pending action and the owner approves or rejects it
        deny   the tool is hidden from the agent and refused if called
  4. Approval: an approved call is checked again (1-3) at the moment it runs, so a rule changed after the
     request was made still applies.

This file has no database or framework imports on purpose, so the rules are easy to read and to test.
"""
from dataclasses import dataclass

ALLOW, ASK, DENY = "allow", "ask", "deny"
POLICIES = (ALLOW, ASK, DENY)
_STRICTNESS = {ALLOW: 0, ASK: 1, DENY: 2}

READ, WRITE, DESTRUCTIVE, EXTERNAL = "read", "write", "destructive", "external"


@dataclass(frozen=True)
class ToolMeta:
    risk: str = WRITE
    default: str = ASK            # policy used when the organization has not chosen one
    floor: str = ALLOW            # the most relaxed policy an organization may choose
    builtin_approval: bool = False  # the tool already prepares its own approval card (email, calendar)


# Every skill must be listed here. A skill that is missing is treated as risky (write + ask) until someone
# classifies it, so adding a new tool can never silently give the agent a new power.
TOOLS: dict[str, ToolMeta] = {
    # reading the organization's own data
    "list_documents": ToolMeta(READ, ALLOW),
    "search_documents": ToolMeta(READ, ALLOW),
    "read_document": ToolMeta(READ, ALLOW),
    "summarize_document": ToolMeta(READ, ALLOW),
    "query_spreadsheet": ToolMeta(READ, ALLOW),
    "list_images": ToolMeta(READ, ALLOW),
    "view_image": ToolMeta(READ, ALLOW),
    "translate_text": ToolMeta(READ, ALLOW),
    "list_scheduled_tasks": ToolMeta(READ, ALLOW),
    "list_calendar_events": ToolMeta(READ, ALLOW),
    # creating or changing something inside Patra Bot
    "compare_documents": ToolMeta(WRITE, ALLOW),
    "extract_table": ToolMeta(WRITE, ALLOW),
    "save_report": ToolMeta(WRITE, ALLOW),
    "generate_image": ToolMeta(WRITE, ALLOW),
    "schedule_task": ToolMeta(WRITE, ALLOW),
    # removing something
    "cancel_scheduled_task": ToolMeta(DESTRUCTIVE, ASK),
    # reaching people outside Patra Bot: always approved by a person, an organization can only block them
    "send_email": ToolMeta(EXTERNAL, ASK, floor=ASK, builtin_approval=True),
    "create_calendar_event": ToolMeta(EXTERNAL, ASK, floor=ASK, builtin_approval=True),
}

UNKNOWN = ToolMeta(WRITE, ASK)


def meta(name: str) -> ToolMeta:
    return TOOLS.get(name, UNKNOWN)


def _stricter(a: str, b: str) -> str:
    return a if _STRICTNESS[a] >= _STRICTNESS[b] else b


def effective_policy(name: str, overrides: dict | None) -> str:
    """The policy that really applies to a tool: the organization's choice (or the default), never below the floor."""
    m = meta(name)
    chosen = (overrides or {}).get(name)
    if chosen not in POLICIES:
        chosen = m.default
    return _stricter(chosen, m.floor)


def needs_prompt(name: str, policy: str) -> bool:
    """True when a call must be saved for approval by the generic mechanism."""
    return policy == ASK and not meta(name).builtin_approval


def clean_policies(raw: dict | None, known) -> dict[str, str]:
    """Checks what an admin sent. Raises ValueError with a message the admin can read."""
    out: dict[str, str] = {}
    for name, policy in (raw or {}).items():
        if name not in known:
            raise ValueError(f"Unknown tool: {name}")
        if policy not in POLICIES:
            raise ValueError(f"'{policy}' is not a valid policy for {name}. Use allow, ask or deny.")
        if _STRICTNESS[policy] < _STRICTNESS[meta(name).floor]:
            raise ValueError(f"{name} reaches people outside Patra Bot, so it can only be set to '{meta(name).floor}' or stricter.")
        out[name] = policy
    return out


def catalog(skills: dict, overrides: dict | None) -> list[dict]:
    """What the admin page shows: every tool, its risk, and the policy that applies now."""
    rows = []
    for name in sorted(skills):
        sk, m = skills[name], meta(name)
        rows.append({
            "name": name, "description": sk.description, "permission": sk.permission, "risk": m.risk,
            "default": m.default, "policy": effective_policy(name, overrides),
            "locked_at_least": m.floor if m.floor != ALLOW else None,
        })
    return rows


def describe_call(name: str, args: dict) -> str:
    """One readable line for the approval card, for example: save_report(title='Q3 summary', kind='summary')."""
    parts = []
    for key, value in (args or {}).items():
        if value in ("", None, [], {}):
            continue
        shown = value if isinstance(value, (int, float, bool)) else repr(str(value)[:60])
        parts.append(f"{key}={shown}")
    return f"Run tool {name}({', '.join(parts)})"[:500]