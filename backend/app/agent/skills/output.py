import asyncio

from pydantic import BaseModel, Field

from app.agent.harness.registry import skill
from app.repositories import reports as reports_repo
from app.services import ai_service


class TranslateArgs(BaseModel):
    text: str = Field(description="The text to translate.")
    target_language: str = Field(description="The language to translate into, for example English, Spanish, Arabic or Nepali.")


class ReportArgs(BaseModel):
    title: str = Field(description="Short report title.")
    content: str = Field(description="The full report text in Markdown, already written.")
    kind: str = Field(default="summary", description="summary, analysis, comparison or other.")


@skill("translate_text", "Translate a short text (a few paragraphs at most) into any language.", TranslateArgs)
async def translate_text(ctx, args):
    return await ai_service.translate_text(args.text, "auto", args.target_language)


@skill("save_report", "Save a finished report so it can be opened later. Write the full report first, then save it.", ReportArgs, permission="extract")
async def save_report(ctx, args):
    if not ctx.user.department_id:
        raise ValueError("Your account has no department, so reports cannot be saved.")
    await asyncio.to_thread(
        reports_repo.save_report, ctx.user, ctx.run_id, args.title, args.kind, args.content, ctx.table,
        ctx.workspace_id,
    )
    return f'Report saved: "{args.title}". Its full text is shown to the user automatically.'