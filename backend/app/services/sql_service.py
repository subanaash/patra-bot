import asyncio
import json
import logging
import re
from time import perf_counter

from app.core import authz, sql_guard
from app.core.config import settings
from app.core.db import reader_conn
from app.repositories import datasets as datasets_repo
from app.services import ai_service
from datetime import datetime, time

logger = logging.getLogger(__name__)

SHOW_ROWS = 50
MAX_ROWS = 200

_SQL_SYSTEM = (
    "You write one PostgreSQL SELECT query that answers the user's question.\n"
    "Rules:\n"
    "- Use only the tables and columns listed below, with the exact names shown. Never add a schema name.\n"
    "- Wrap every table and column name in double quotes.\n"
    "- One statement, SELECT only. No comments, no WITH RECURSIVE, no FOR UPDATE, no INTO.\n"
    "- Only common functions are allowed: aggregates (count, sum, avg, min, max, string_agg...), window functions, "
    "lower, upper, trim, substring, replace, concat, split_part, round, abs, coalesce, nullif, greatest, least, "
    "date_trunc, date_part, extract, to_char, age. Anything else is refused.\n"
    "- Use ILIKE for matching text. Numeric and date columns can be used in SUM, AVG, MIN, MAX, "
    "date_trunc and so on.\n"
    "- Add ORDER BY and a sensible LIMIT when the question asks for top or latest rows.\n"
    "- If the question cannot be answered from these tables, reply with exactly CANNOT_ANSWER.\n"
    "- Reply with the SQL only. No explanation and no markdown.\n\n"
    "TABLES:\n{schema}"
)

_SUMMARY_SYSTEM = (
    "Answer the user's question in one or two short sentences, using only the rows given. "
    "Do not mention SQL. If the question is in Devanagari, reply in Devanagari; if it is in Latin/English letters "
    "(even romanized Nepali or Hindi), reply in English only."
)


SQLValidationError = sql_guard.SQLValidationError
# Kept under its old name: the checks themselves live in app/core/sql_guard.py (token-based, allow-list).
validate_select = sql_guard.validate_select


def _check_cost(conn, wrapped: str) -> None:
    """Asks the planner what the query would cost and refuses a huge one BEFORE it runs (nothing is executed)."""
    row = conn.execute("EXPLAIN (FORMAT JSON) " + wrapped).fetchone()
    plan = row[0][0]["Plan"] if row and row[0] else {}
    cost = float(plan.get("Total Cost", 0))
    if cost > settings.sql_max_plan_cost:
        raise SQLValidationError("too_expensive", "That query would be too heavy to run. Ask for a narrower result.")


def _safe_error(exc: Exception) -> str:
    """An error message that is fine to show the model and the user: no schema names, no connection details."""
    if isinstance(exc, SQLValidationError):
        return str(exc)
    diag = getattr(exc, "diag", None)
    message = (getattr(diag, "message_primary", None) or "The query could not be run.")[:200]
    return re.sub(r"\b(dept|rd)_[0-9a-f]{32}\b", "", message)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0, 0) else v.strftime("%Y-%m-%d %H:%M")
    return str(v)

def run_query(department_id: str, query: str, allowed_tables: set[str] | None = None):
    """Validates the query, then runs it as the department's read-only user. Returns (sql, columns, rows)."""
    safe = validate_select(query, allowed_tables)
    wrapped = f"SELECT * FROM ({safe}) AS q LIMIT {MAX_ROWS}"
    with reader_conn(department_id) as conn:      # read-only transaction, statement timeout, own schema only
        _check_cost(conn, wrapped)
        cur = conn.execute(wrapped)
        columns = [c.name for c in cur.description]
        rows = [[_cell(v) for v in row] for row in cur.fetchmany(MAX_ROWS)]
    return safe, columns, rows


async def _audit(user, workspace_id: str, action: str, outcome: str, detail: dict) -> None:
    if settings.sql_audit_queries:
        await asyncio.to_thread(
            authz.audit, user, action, workspace_id, "spreadsheet_query", None, detail, None, outcome
        )


def _schema_text(datasets: list[dict]) -> str:
    blocks = []
    for d in datasets:
        cols = ", ".join(f'{c["name"]} {c["type"]} (header "{c["original"]}")' for c in d["columns"])
        blocks.append(
            f'Table {d["table_name"]} - "{d["title"]}", {d["row_count"]} rows\n'
            f"Columns: {cols}\n"
            f'Example rows: {json.dumps(d["sample"], ensure_ascii=False)}'
        )
    return "\n\n".join(blocks)


async def _generate(question, schema, history, previous=None, error=None) -> str:
    user = question
    if previous:
        user += f"\n\nYour previous query failed.\nQuery: {previous}\nError: {error}\nWrite a corrected query."
    raw = await ai_service.ask(_SQL_SYSTEM.format(schema=schema), user, history)
    return re.sub(r"^```(?:sql)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE).strip()


async def answer(
    user, question: str, document_ids: list[str] | None, history: list[dict] | None,
    summarize: bool = True, workspace_id: str | None = None,
) -> dict:
    """Answers a data question from the spreadsheets of ONE workspace the user is a member of."""
    if not workspace_id:
        return {
            "text": "Spreadsheet questions need a workspace. Ask them inside a workspace in the Patra Bot chat.",
            "table": None, "sql": "",
        }
    try:
        access = await asyncio.to_thread(authz.require_workspace, user, workspace_id, "read")
    except (authz.NotFound, authz.Forbidden):
        return {"text": "Workspace not found.", "table": None, "sql": ""}
    if not access.department_id:
        return {"text": "This workspace has no spreadsheets.", "table": None, "sql": ""}

    datasets = await asyncio.to_thread(
        datasets_repo.list_for_workspace, user, access.workspace_id, access.department_id, document_ids
    )
    if not datasets:
        return {"text": "I could not find a spreadsheet to query. Upload a CSV or Excel file first.", "table": None, "sql": ""}
    schema = _schema_text(datasets)
    allowed = {d["table_name"].lower() for d in datasets}

    query, previous, error = "", None, None
    for attempt in (1, 2):  # one retry, with the (cleaned) error fed back to the model
        query = await _generate(question, schema, history, previous, error)
        if query.upper().startswith("CANNOT_ANSWER"):
            return {"text": "That question cannot be answered from your uploaded spreadsheets.", "table": None, "sql": ""}
        started = perf_counter()
        try:
            safe, columns, rows = await asyncio.to_thread(run_query, access.department_id, query, allowed)
            await _audit(user, access.workspace_id, "sql.query", "success", {
                "sql": safe, "tables": sql_guard.referenced_tables(safe), "rows": len(rows),
                "ms": round((perf_counter() - started) * 1000), "attempt": attempt,
            })
            break
        except SQLValidationError as exc:       # the guard refused it: this is the event to watch
            logger.warning("SQL blocked (%s): %s", exc.code, query[:200])
            await _audit(user, access.workspace_id, "sql.blocked", "denied", {
                "sql": query[:2000], "reason": exc.code, "attempt": attempt,
            })
            previous, error = query, _safe_error(exc)
        except Exception as exc:
            logger.warning("SQL attempt failed: %s", exc)
            await _audit(user, access.workspace_id, "sql.error", "error", {
                "sql": query[:2000], "error": _safe_error(exc), "attempt": attempt,
            })
            previous, error = query, _safe_error(exc)
    else:
        return {
            "text": "I could not turn that question into a working query. Try asking it a different way.",
            "table": None,
            "sql": query,
        }

    if not rows:
        return {"text": "The query ran, but no rows matched.", "table": None, "sql": safe}

    if summarize and len(rows) <= 20:
        text = await ai_service.ask(_SUMMARY_SYSTEM, f"Question: {question}\nColumns: {columns}\nRows: {rows}")
    else:
        count = f"{MAX_ROWS}+" if len(rows) >= MAX_ROWS else str(len(rows))
        text = f"Found {count} rows."
    if len(rows) > SHOW_ROWS:
        text += f" Showing the first {SHOW_ROWS}."

    return {"text": text, "table": {"columns": columns, "rows": rows[:SHOW_ROWS]}, "sql": safe}