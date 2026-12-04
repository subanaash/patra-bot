"""The one writer for the audit trail (table: audit_logs).

* record()          writes a row. It never breaks the request, but a failure is logged loudly.
* security_event()  for things attackers can trigger over and over (failed sign-ins, rate limits, blocked SQL):
                    the same event from the same source is written at most once per `every` seconds,
                    so an attack cannot flood the table.
Rows are stamped with the request id and client IP of the current request, secrets are removed from the detail,
and the table itself is append-only (migration 0007).
"""
import json
import logging
import time

from app.core import request_context
from app.core.config import settings
from app.core.db import get_conn

logger = logging.getLogger(__name__)

_SECRET_KEYS = ("password", "secret", "token", "api_key", "apikey", "authorization", "key_hash")
_MAX_DETAIL_CHARS = 8000


def scrub(value, depth: int = 0):
    """Removes secrets from audit details and keeps them small."""
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        return {
            str(k): ("[redacted]" if any(s in str(k).lower() for s in _SECRET_KEYS) else scrub(v, depth + 1))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [scrub(v, depth + 1) for v in list(value)[:50]]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "…"
    return value


def record(user, action: str, workspace_id=None, target_type: str | None = None, target_id=None,
           detail: dict | None = None, organization_id: str | None = None, outcome: str = "success") -> None:
    if not settings.audit_enabled:
        return
    try:
        payload = json.dumps(scrub(detail or {}), default=str)
        if len(payload) > _MAX_DETAIL_CHARS:
            payload = json.dumps({"truncated": True, "preview": payload[:_MAX_DETAIL_CHARS // 2]})
        ctx = request_context.snapshot()
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO audit_logs (organization_id, workspace_id, actor_id, action, target_type, target_id,
                                           detail, outcome, ip, request_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)""",
                [
                    organization_id or (user.organization_id if user else None),
                    str(workspace_id) if workspace_id else None,
                    user.id if user else None,
                    action,
                    target_type,
                    str(target_id) if target_id else None,
                    payload,
                    outcome,
                    ctx["ip"],
                    ctx["request_id"],
                ],
            )
    except Exception:
        logger.exception("Could not write audit log for %s", action)


_last_seen: dict[str, float] = {}


def security_event(action: str, detail: dict | None = None, user=None, source: str = "", every: float = 30.0,
                   outcome: str = "denied", workspace_id=None) -> bool:
    """Throttled record() for events anyone can trigger. Returns True when a row was written."""
    now = time.monotonic()
    key = f"{action}|{source or (user.id if user else '')}"
    last = _last_seen.get(key)
    if last is not None and now - last < every:
        return False
    if len(_last_seen) > 5000:   # keep memory small under attack
        for k in [k for k, v in _last_seen.items() if now - v > every]:
            del _last_seen[k]
    _last_seen[key] = now
    record(user, action, workspace_id, detail=detail, outcome=outcome)
    return True