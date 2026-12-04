import asyncio
import contextvars

import mcp.types as types
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.responses import JSONResponse

import app.agent.skills  
from app.core.security import Principal, user_from_key
from app.agent.harness import permissions
from app.agent.harness.context import SkillContext
from app.agent.harness.organization import get_organization
from app.agent.harness.registry import SKILLS, run_skill
from app.repositories import runs

_current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("mcp_user", default=None)


async def _allowed(user: Principal):
    org = await asyncio.to_thread(get_organization, user.organization_id)
    allowed = org["skills"]
    policies = org.get("tool_policies") or {}
    return [
        s for s in SKILLS.values()
        if (allowed is None or s.name in allowed)
        and user.can(s.permission)
        and permissions.effective_policy(s.name, policies) != permissions.DENY   # blocked tools are not even listed
    ]


def _markdown(table: dict) -> str:
    head = "| " + " | ".join(table["columns"]) + " |"
    line = "| " + " | ".join("---" for _ in table["columns"]) + " |"
    rows = ["| " + " | ".join(r) + " |" for r in table["rows"]]
    return "\n".join([head, line, *rows])


def _text(message: str, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], is_error=is_error)


async def on_list_tools(ctx, params) -> types.ListToolsResult:
    user = _current.get()
    if not user:
        return types.ListToolsResult(tools=[])
    return types.ListToolsResult(
        tools=[
            types.Tool(name=s.name, description=s.description, input_schema=s.args.model_json_schema())
            for s in await _allowed(user)
        ]
    )


async def on_call_tool(ctx, params) -> types.CallToolResult:
    user = _current.get()
    if not user:
        return _text("Not signed in.", True)
    sk = next((s for s in await _allowed(user) if s.name == params.name), None)
    if not sk:
        return _text(f"Unknown tool or not allowed for your role: {params.name}", True)

    run_id = await asyncio.to_thread(runs.start_run, user, "mcp", f"MCP tool: {params.name}")
    skill_ctx = SkillContext(user=user, workspace_id="", document_ids=[], run_id=run_id, source="mcp")
    output, status = await run_skill(sk, skill_ctx, params.arguments or {})
    await asyncio.to_thread(runs.finish_run, run_id, params.name, output, status)
    if status in ("error", "denied"):   # "denied" also covers tools that need approval, which MCP cannot show
        return _text(output, True)

    parts = [types.TextContent(type="text", text=output)]
    if skill_ctx.table:
        parts.append(types.TextContent(type="text", text=_markdown(skill_ctx.table)))
    return types.CallToolResult(content=parts)


server = Server(
    "patra-bot",
    instructions="Tools for searching and analysing your organization's documents and spreadsheets. "
    "You only see your own department's data.",
    on_list_tools=on_list_tools,
    on_call_tool=on_call_tool,
)

session_manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)


class McpApp:
    """The /mcp endpoint. It uses the same API keys as the website, so the same department rules apply."""

    async def __call__(self, scope, receive, send):
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        scheme, _, key = headers.get("authorization", "").partition(" ")
        user = await user_from_key(key) if scheme.lower() == "bearer" and key.strip() else None
        if not user:
            response = JSONResponse(
                {"error": "Missing or invalid API key."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        token = _current.set(user)
        try:
            await session_manager.handle_request(scope, receive, send)
        finally:
            _current.reset(token)