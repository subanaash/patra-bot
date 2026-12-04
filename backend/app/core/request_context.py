"""Per-request context (request id, client IP) shared by the access log, the rate limiter and the audit log.

contextvars follow the request into run_in_threadpool / asyncio.to_thread, so code deep inside a repository
can still stamp its audit row with the request id and IP without passing them around.
"""
import contextvars
import logging
import re
import time
import uuid

from app.core.config import settings

access_log = logging.getLogger("patra.access")

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
client_ip_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("client_ip", default=None)

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def snapshot() -> dict:
    return {"request_id": request_id_var.get(), "ip": client_ip_var.get()}


def client_ip(scope) -> str:
    """The caller's IP. X-Forwarded-For is believed ONLY for the number of proxies you say you run
    (TRUSTED_PROXY_COUNT), counted from the right, because anyone can send that header themselves."""
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    hops = settings.trusted_proxy_count
    if hops <= 0:
        return peer
    raw = dict(scope["headers"]).get(b"x-forwarded-for", b"").decode("latin-1")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return parts[-hops] if len(parts) >= hops else peer


class RequestContextMiddleware:
    """Gives every request an id (returned as X-Request-ID), remembers the client IP and writes one access-log line."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        sent = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = sent if _SAFE_ID.match(sent) else uuid.uuid4().hex
        ip = client_ip(scope)
        scope.setdefault("state", {})["request_id"] = rid
        scope["state"]["client_ip"] = ip
        t1, t2 = request_id_var.set(rid), client_ip_var.set(ip)
        started = time.perf_counter()
        status = {"code": 0}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if scope["path"] != "/health":
                access_log.info(
                    "%s %s -> %s %.0fms ip=%s rid=%s",
                    scope["method"], scope["path"], status["code"] or "-",
                    (time.perf_counter() - started) * 1000, ip, rid,
                )
            request_id_var.reset(t1)
            client_ip_var.reset(t2)