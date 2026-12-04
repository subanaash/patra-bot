import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route
from app.api.actions import router as actions_router
from app.api.integrations import router as integrations_router
from app.api.schedules import router as schedules_router
from app.api.workspaces import router as workspaces_router
from app.api.admin import router as admin_router
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.compare import router as compare_router
from app.api.documents import router as documents_router
from app.api.organization import router as organization_router
from app.api.records import router as records_router
from app.api.reports import router as reports_router
from app.api.translate import router as translate_router
from app.core.config import settings
from app.core.db import init_db, pool
from app.core.ratelimit import RateLimitMiddleware
from app.core.request_context import RequestContextMiddleware
from app.mcp_server import McpApp, session_manager
from app.services import scheduler
from app.api.state import router as state_router
from app.api.images import router as images_router   



@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_production and settings.reader_secret == "dev-only-change-me":
        raise RuntimeError("Set a real READER_SECRET in the environment before running in production.")
    if settings.is_production and settings.google_configured and not settings.token_encryption_key:
        raise RuntimeError("Set TOKEN_ENCRYPTION_KEY in the environment before running in production.")
    if settings.is_production and not settings.audit_enabled:
        raise RuntimeError("AUDIT_ENABLED must stay true in production.")
    if settings.is_production and settings.trusted_proxy_count == 0:
        logging.getLogger(__name__).warning(
            "TRUSTED_PROXY_COUNT is 0: rate limits and audit rows use the connecting address. "
            "Behind a reverse proxy or load balancer set it to the number of proxies, or every user shares one IP."
        )
    init_db()
    pool.open(wait=True)
    background = asyncio.create_task(scheduler.loop()) if settings.scheduler_enabled else None
    try:
        async with session_manager.run():
            yield
    finally:
        if background:
            background.cancel()
            try:
                await background
            except asyncio.CancelledError:
                pass
        pool.close()


app = FastAPI(
    title="Patra Bot API",
    description="Multilingual document intelligence platform",
    version="0.3.0",
    lifespan=lifespan,
    # hide the interactive API docs when published
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Middleware order: the one added LAST is the outermost. Request flow:
#   CORS -> request id / access log -> rate limit -> routes
# so rate-limit errors still carry CORS headers and an X-Request-ID.
app.add_middleware(
    RateLimitMiddleware,
    general=settings.rate_limit_general,
    chat=settings.rate_limit_chat,
    mcp=settings.rate_limit_mcp,
    register=settings.rate_limit_register,
)
app.add_middleware(RequestContextMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining", "Retry-After"],
)

for router in (
    auth_router,
    chat_router,
    documents_router,
    translate_router,
    compare_router,
    records_router,
    reports_router,
    state_router,
    images_router,     
    organization_router,
    workspaces_router,
    admin_router,
    audit_router,
    integrations_router,
    schedules_router,
    actions_router,
):

    app.include_router(router)

# The MCP server, for other AI tools to use Patra Bot's skills
app.router.routes.append(Route("/mcp", McpApp()))
app.router.routes.append(Route("/mcp/", McpApp()))


@app.get("/")
async def root():
    return {"message": "Welcome to Patra Bot API", "status": "running"}


@app.get("/health")
async def health():
    return {"status": "healthy"}