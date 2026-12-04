#!/usr/bin/env python3
"""Checks whether the Patra Bot MCP server is fully connected, partly connected, or down.

No installs needed (standard library only). Start the backend first, then run:

    python check_mcp.py --key YOUR_API_KEY
    python check_mcp.py --url http://localhost:8000 --key YOUR_API_KEY --deep

Get an API key with:  python -m app.scripts.manage create-user --email you@x.com --name You --role admin
(the key is shown only once). You can also set it as the PATRA_API_KEY environment variable.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

OK, BAD, WARN = "PASS", "FAIL", "WARN"
results: list[tuple[str, str, str]] = []


def record(status: str, name: str, detail: str = "") -> bool:
    results.append((status, name, detail))
    print(f"  [{status}] {name}" + (f"  -  {detail}" if detail else ""))
    return status == OK


def http(method: str, url: str, body=None, key: str | None = None, timeout: int = 20):
    headers = {"Accept": "application/json, text/event-stream"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # connection refused, timeout, DNS...
        return 0, str(e)


def rpc(url: str, key: str, method: str, params=None, rid: int = 1):
    status, text = http("POST", url, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}, key)
    if status != 200:
        return status, None, text
    text = text.strip()
    if text.startswith("event:") or text.startswith("data:"):  # server answered as an event stream
        text = next((l[5:].strip() for l in text.splitlines() if l.startswith("data:")), "{}")
    try:
        return status, json.loads(text), text
    except json.JSONDecodeError:
        return status, None, text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000", help="Backend base URL")
    ap.add_argument("--key", default=os.environ.get("PATRA_API_KEY", ""), help="API key (or PATRA_API_KEY env)")
    ap.add_argument("--deep", action="store_true", help="Also call search_documents (needs the AI/embedding key to work)")
    a = ap.parse_args()
    base, mcp_url = a.url.rstrip("/"), a.url.rstrip("/") + "/mcp"

    print(f"\nChecking Patra Bot MCP at {mcp_url}\n")

    # 1. Is the backend running at all?
    s, t = http("GET", f"{base}/health")
    up = record(OK if s == 200 else BAD, "Backend is running (/health)", f"HTTP {s} {t[:80]}" if s != 200 else t.strip()[:80])

    # 2. Is the /mcp route mounted and protected?
    s, t = http("POST", mcp_url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    route = record(OK if s == 401 else BAD, "/mcp route exists and requires a key",
                   "got 401 as expected" if s == 401 else f"expected 401, got {s}: {t[:80]}")

    s, t = http("POST", mcp_url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, key="wrong-key")
    record(OK if s == 401 else BAD, "Wrong key is rejected", f"HTTP {s}")

    authed = tools_ok = call_ok = False
    names: list[str] = []
    if not a.key:
        record(WARN, "API key not provided", "pass --key or set PATRA_API_KEY to test the signed-in steps")
    else:
        # 3. Handshake with a real key
        s, body, raw = rpc(mcp_url, a.key, "initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check_mcp", "version": "1.0"}})
        if s == 200 and body and "result" in body:
            info = body["result"].get("serverInfo", {})
            authed = record(OK, "Key accepted + handshake (initialize)", f"server={info.get('name')} v{info.get('version')}")
        elif s == 401:
            record(BAD, "Key accepted + handshake (initialize)", "401: the key is wrong, or the user was deleted")
        else:
            record(BAD, "Key accepted + handshake (initialize)", f"HTTP {s}: {raw[:120]}")

        # 4. Tools visible for this user
        if authed:
            s, body, raw = rpc(mcp_url, a.key, "tools/list", rid=2)
            tools = (body or {}).get("result", {}).get("tools", []) if body else []
            names = [x["name"] for x in tools]
            if tools:
                tools_ok = record(OK, f"Tools available ({len(tools)})", ", ".join(names))
            else:
                record(BAD, "Tools available", f"0 tools. Role may lack permission, or the organization disabled skills. {raw[:100]}")

        # 5. A real tool call that needs the database
        if tools_ok:
            if "list_documents" in names:
                s, body, raw = rpc(mcp_url, a.key, "tools/call", {"name": "list_documents", "arguments": {}}, rid=3)
                res = (body or {}).get("result", {})
                text = " ".join(c.get("text", "") for c in res.get("content", []))
                call_ok = record(OK if body and not res.get("isError") else BAD,
                                 "Tool call works (list_documents -> database)", text[:90].replace("\n", " ") or raw[:90])
            else:
                record(WARN, "Tool call", "list_documents not allowed for this user, skipped")

            if a.deep and "search_documents" in names:
                s, body, raw = rpc(mcp_url, a.key, "tools/call",
                                   {"name": "search_documents", "arguments": {"query": "test"}}, rid=4)
                res = (body or {}).get("result", {})
                text = " ".join(c.get("text", "") for c in res.get("content", []))
                record(OK if body and not res.get("isError") else BAD,
                       "Deep call works (search_documents -> embeddings/AI)", text[:90].replace("\n", " ") or raw[:90])

    # Verdict
    print()
    if not up:
        verdict = "DOWN - the backend is not reachable. Start it (uvicorn app.main:app --reload) and check DATABASE_URL."
    elif not route:
        verdict = "PARTLY CONNECTED - backend is up but /mcp is not responding correctly. Check app/main.py mounts /mcp."
    elif not a.key:
        verdict = "PARTLY TESTED - server and route are fine. Re-run with --key to test sign-in, tools and a real call."
    elif not authed:
        verdict = "PARTLY CONNECTED - server is up, but your key was not accepted."
    elif not tools_ok:
        verdict = "PARTLY CONNECTED - signed in, but no tools are visible (role permission or organization settings)."
    elif not call_ok and "list_documents" in names:
        verdict = "PARTLY CONNECTED - signed in and tools listed, but a real tool call failed (database or AI service)."
    else:
        verdict = "FULLY CONNECTED - server, sign-in, tools and a real call all work."
    print("VERDICT:", verdict, "\n")
    return 0 if verdict.startswith("FULLY") else 1


if __name__ == "__main__":
    sys.exit(main())