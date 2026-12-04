import asyncio

from pydantic import BaseModel, Field

from app.agent.harness.organization import record_columns
from app.agent.harness.registry import skill
from app.core import authz
from app.repositories import records as records_repo
from app.services import ai_service, sql_service
from app.agent.skills.documents import DocArgs, load_document


class QueryArgs(BaseModel):
    question: str = Field(description="The data question in plain words, with all the detail needed. It is turned into SQL.")


class ExtractArgs(DocArgs):
    record_type: str = Field(
        default="generic",
        description="A short name for the kind of record, in the user's own words, for example invoice, attendance sheet, delivery note or lab result.",
    )
    columns: str = Field(
        default="",
        description="Optional comma-separated column names. Leave empty to use the saved template for this record type, or let the tool choose.",
    )


@skill(
    "query_spreadsheet",
    "Answer numeric questions about uploaded CSV or Excel data: totals, counts, averages, rankings, filters, grouping. Shows a table to the user.",
    QueryArgs,
)
async def query_spreadsheet(ctx, args):
    res = await sql_service.answer(
        ctx.user, args.question, ctx.document_ids or None, None, summarize=False, workspace_id=ctx.workspace_id
    )
    ctx.log_extra["sql"] = res["sql"]
    table = res["table"]
    if not table:
        return res["text"]
    ctx.table = table
    lines = "\n".join(" | ".join(row) for row in table["rows"][:30])
    return f'{" | ".join(table["columns"])}\n{lines}\n(The full table is shown to the user automatically.)'


@skill(
    "extract_table",
    "Pull a structured table (fields and rows) out of a document and save it in the database. Shows the table.",
    ExtractArgs,
    permission="extract",
)
async def extract_table(ctx, args):
    doc = await load_document(ctx, args.document_id)
    # the user must be allowed to extract in the workspace the document lives in
    await asyncio.to_thread(authz.require_workspace, ctx.user, doc["workspace_id"], "extract")
    columns = args.columns or await asyncio.to_thread(record_columns, ctx.user.organization_id, args.record_type)
    table = await ai_service.extract_table(doc["full_text"], args.record_type, columns)
    if not table["rows"]:
        return "No rows could be extracted from this document."
    await asyncio.to_thread(records_repo.save_table, doc["id"], doc["department_id"], args.record_type, table)
    ctx.table = table
    return f'Saved {len(table["rows"])} rows as "{args.record_type}" records. The table is shown to the user automatically.'