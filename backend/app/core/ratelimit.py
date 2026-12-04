"""In-memory rate limiter and sign-in lockout (no extra packages).

What it does
  * sliding-window limits per API key (or per IP when there is no key), with a separate bucket for chat,
    uploads, MCP and sign-up, and a second, longer window for chat (it uses AI quota)
  * a per-IP ceiling on top of the per-key limit, so inventing fake keys does not give an attacker fresh budgets
  * a lockout: too many 401 answers from one IP in a few minutes and that IP is refused for a while
  * standard headers (X-RateLimit-*, Retry-After) and an audit row for every limit that is hit (throttled)
It is per process. With several server instances use a shared store such as Redis.
"""
import asyncio
import hashlib
import logging
import time
from collections import defaultdict, deque

from starlette.responses import JSONResponse

from app.core import audit
from app.core.config import settings
from app.core.request_context import client_ip

logger = logging.getLogger(__name__)

MINUTE = 60.0
HOUR = 3600.0
FAIL_WINDOW = 300.0
MAX_TRACKED = 50_000          # hard cap on remembered keys, so a flood cannot exhaust memory

_background: set[asyncio.Task] = set()


class SlidingWindows:
    """Counts hits inside a time window. Pure logic, so it is easy to test."""

    def __init__(self):
        self.hits: dict[tuple, deque] = defaultdict(deque)

    def check(self, key: tuple, limit: int, window: float, now: float, consume: bool = True):
        """Returns (allowed, remaining, seconds_until_a_slot_frees)."""
        q = self.hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False, 0, max(1, int(window - (now - q[0])) + 1)
        if consume:
            q.append(now)
        return True, max(0, limit - len(q)), 0

    def sweep(self, now: float, max_window: float) -> None:
        for k in [k for k, v in self.hits.items() if not v or now - v[-1] > max_window]:
            del self.hits[k]
        if len(self.hits) > MAX_TRACKED:   # still too many: forget the oldest half
            for k in sorted(self.hits, key=lambda k: self.hits[k][-1])[: len(self.hits) // 2]:
                del self.hits[k]


class RateLimitMiddleware:
    def __init__(self, app, general: int = 120, chat: int = 20, mcp: int = 60, register: int = 5,
                 upload: int | None = None, chat_hourly: int | None = None, per_ip: int | None = None,
                 fail_limit: int | None = None, lockout: int | None = None):
        self.app = app
        self.enabled = settings.rate_limit_enabled
        # bucket -> list of (limit, window seconds); the first entry is the one shown in the headers
        self.limits = {
            "register": [(register, MINUTE)],
            "chat": [(chat, MINUTE), (chat_hourly or settings.rate_limit_chat_hour, HOUR)],
            "mcp": [(mcp, MINUTE)],
            "upload": [(upload or settings.rate_limit_upload, MINUTE)],
            "general": [(general, MINUTE)],
        }
        self.per_ip = per_ip or settings.rate_limit_ip_general
        self.fail_limit = fail_limit or settings.rate_limit_auth_failures
        self.lockout = lockout or settings.rate_limit_lockout_seconds
        self.windows = SlidingWindows()
        self.failures = SlidingWindows()
        self.locked: dict[str, float] = {}
        self.last_sweep = time.monotonic()

    # ---- classification ------------------------------------------------------------------------
    @staticmethod
    def _bucket(scope) -> str:
        path, method = scope["path"], scope["method"]
        if path.startswith("/api/auth/register"):
            return "register"
        if path.startswith("/api/chat"):
            return "chat"
        if path.startswith("/mcp"):
            return "mcp"
        if method in ("POST", "PUT", "PATCH") and path.startswith(("/api/documents", "/api/images", "/api/speech")):
            return "upload"
        return "general"

    @staticmethod
    def _who(scope, ip: str) -> str:
        auth = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        if auth and not scope["path"].startswith("/api/auth/register"):
            return "k:" + hashlib.sha256(auth.encode()).hexdigest()[:16]
        return "ip:" + ip

    # ---- helpers -------------------------------------------------------------------------------
    def _audit_async(self, action: str, detail: dict, source: str) -> None:
        """Writes the audit row in a thread without making the rejected request wait for the database."""
        try:
            task = asyncio.get_running_loop().create_task(
                asyncio.to_thread(audit.security_event, action, detail, None, source, 60.0)
            )
            _background.add(task)
            task.add_done_callback(_background.discard)
        except RuntimeError:
            pass

    @staticmethod
    async def _reject(scope, receive, send, retry: int, message: str, limit: int | None = None) -> None:
        headers = {"Retry-After": str(retry)}
        if limit is not None:
            headers.update({"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(retry)})
        await JSONResponse({"detail": message}, status_code=429, headers=headers)(scope, receive, send)

    # ---- the middleware ------------------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        if (not self.enabled or scope["type"] != "http" or scope["method"] == "OPTIONS"
                or scope["path"] == "/health"):
            return await self.app(scope, receive, send)

        now = time.monotonic()
        ip = client_ip(scope)
        bucket = self._bucket(scope)
        who = self._who(scope, ip)
        path = scope["path"]

        # 1. locked out after repeated failed sign-ins
        until = self.locked.get(ip)
        if until and until > now:
            retry = int(until - now) + 1
            self._audit_async("security.lockout_refused", {"ip": ip, "path": path}, f"lock:{ip}")
            return await self._reject(scope, receive, send, retry, f"Too many failed sign-in attempts. Try again in {retry} seconds.")
        if until:
            self.locked.pop(ip, None)

        # 2. per-IP ceiling (blocks key-rotation tricks)
        ok, _, retry = self.windows.check(("ip", ip), self.per_ip, MINUTE, now)
        if not ok:
            self._audit_async("security.rate_limited", {"ip": ip, "bucket": "ip", "path": path}, f"ip:{ip}")
            return await self._reject(scope, receive, send, retry, f"Too many requests. Please wait {retry} seconds and try again.", self.per_ip)

        # 3. the bucket's own windows. Check all first, then consume, so a refused request uses no budget.
        shown = None
        for limit, window in self.limits[bucket]:
            ok, remaining, retry = self.windows.check((bucket, who, window), limit, window, now, consume=False)
            if not ok:
                self._audit_async(
                    "security.rate_limited",
                    {"ip": ip, "bucket": bucket, "window_seconds": int(window), "limit": limit, "path": path},
                    f"{bucket}:{who}:{int(window)}",
                )
                return await self._reject(scope, receive, send, retry, f"Too many requests. Please wait {retry} seconds and try again.", limit)
        for limit, window in self.limits[bucket]:
            _, remaining, _ = self.windows.check((bucket, who, window), limit, window, now)
            if shown is None:
                shown = (limit, remaining)

        if now - self.last_sweep > 300:
            self.last_sweep = now
            self.windows.sweep(now, HOUR)
            self.failures.sweep(now, FAIL_WINDOW)
            self.locked = {k: v for k, v in self.locked.items() if v > now}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                if shown:
                    headers.append((b"x-ratelimit-limit", str(shown[0]).encode()))
                    headers.append((b"x-ratelimit-remaining", str(shown[1]).encode()))
                if message["status"] == 401:
                    self._note_failure(ip, path)
            await send(message)

        await self.app(scope, receive, send_wrapper)

    def _note_failure(self, ip: str, path: str) -> None:
        now = time.monotonic()
        ok, _, _ = self.failures.check(("fail", ip), self.fail_limit, FAIL_WINDOW, now)
        if not ok:
            self.locked[ip] = now + self.lockout
            self.failures.hits.pop(("fail", ip), None)
            logger.warning("Locked out %s for %ss after repeated failed sign-ins", ip, self.lockout)
            self._audit_async("security.lockout", {"ip": ip, "seconds": self.lockout, "path": path}, f"lockout:{ip}")