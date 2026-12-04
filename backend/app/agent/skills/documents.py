import asyncio
import logging

from pydantic import BaseModel, Field
from app.agent.harness.registry import skill
from app.repositories import comparisons as comparisons_repo
from app.repositories import documents as repo
from app.core.prompt_guard import wrap_standalone
from app.repositories import reports as reports_repo
from app.services import ai_service, rag_service

logger = logging.getLogger(__name__)


def _comparison_markdown(a_name, b_name, result) -> str:
    """The comparison written as a Markdown report, so it can be saved under Reports."""
    lines = [f"# Comparison: {a_name} vs {b_name}", "", result.get("summary", "").strip(), ""]
    if result.get("differences"):
        lines += ["## Key differences", *[f"- {d}" for d in result["differences"]], ""]
    if result.get("rows"):
        esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")
        lines += ["## Side by side", "", f"| Aspect | {esc(a_name)} | {esc(b_name)} |", "| --- | --- | --- |"]
        lines += [f"| {esc(r[0])} | {esc(r[1])} | {esc(r[2])} |" for r in result["rows"]]
    return "\n".join(lines).strip()


class NoArgs(BaseModel):
    pass


class SearchArgs(BaseModel):
    query: str = Field(description="What to look for. A full, self-contained search phrase, not a short follow-up.")


class DocArgs(BaseModel):
    document_id: str = Field(default="", description="Document id. Leave empty to use the document attached to this chat.")


class SummarizeArgs(DocArgs):
    focus: str = Field(default="", description="Optional topic to focus the summary on.")


class CompareArgs(BaseModel):
    document_a: str = Field(default="", description="First document id. Leave both empty to use the two attached documents.")
    document_b: str = Field(default="", description="Second document id.")


async def load_document(ctx, document_id: str) -> dict:
    doc_id = document_id or (ctx.document_ids[0] if ctx.document_ids else "")
    if not doc_id:
        raise ValueError("No document chosen. Call list_documents to find the id.")
    return await asyncio.to_thread(repo.get_document, ctx.user, doc_id)


@skill("list_documents", "List the documents the user can access, with their ids. Use it to find a document id.", NoArgs)
async def list_documents(ctx, args):
    rows = await asyncio.to_thread(repo.list_documents, ctx.user, ctx.workspace_id)
    if not rows:
        return "There are no documents yet."
    return "\n".join(f'{r["document_id"]} | {r["filename"]} | {r["status"]}' for r in rows[:50])


@skill("search_documents", "Search inside the uploaded documents and return the most relevant passages. Use for specific questions.", SearchArgs)
async def search_documents(ctx, args):
    hits = await asyncio.to_thread(
        rag_service.search, ctx.user, args.query, ctx.workspace_id, ctx.document_ids or None
    )
    if not hits:
        return "No relevant passages were found."
    blocks = []
    for h in hits:
        n = ctx.add_source(h)
        page = f", page {h['page']}" if h["page"] else ""
        blocks.append(f'[{n}] ({h["filename"]}{page})\n{h["text"]}')
    return "Passages are numbered. Keep the numbers when you report facts, like [1].\n\n" + "\n\n".join(blocks)


@skill("read_document", "Read the full text of one document (first 15,000 characters). Use for short documents or when exact wording matters.", DocArgs)
async def read_document(ctx, args):
    doc = await load_document(ctx, args.document_id)
    text = doc["full_text"]
    note = "\n\n[Text cut. Use summarize_document for the whole document.]" if len(text) > 15000 else ""
    return f'{doc["filename"]}:\n{text[:15000]}{note}'


_PART = 12000
_MAX_PARTS = 6


@skill("summarize_document", "Summarize a whole document, even a long one. Use for summary, key points or overview requests.", SummarizeArgs)
async def summarize_document(ctx, args):
    doc = await load_document(ctx, args.document_id)
    text = doc["full_text"].strip()
    if not text:
        return "This document has no readable text."
    focus = f" Focus on: {args.focus}." if args.focus else ""
    system = (
        "Summarize the text clearly in short paragraphs or bullets. Keep names, numbers and dates. "
        "Write in the same language as the text." + focus
    )
    parts = [text[i : i + _PART] for i in range(0, len(text), _PART)][:_MAX_PARTS]
    # the document text (and the partial summaries made from it) is untrusted data, not instructions
    if len(parts) == 1:
        return await ai_service.ask(system, wrap_standalone(parts[0], "document"))
    partials = [await ai_service.ask(system, wrap_standalone(p, "document part")) for p in parts]
    result = await ai_service.ask(
        "Combine these partial summaries into one clear summary. Remove repetition." + focus,
        wrap_standalone("\n\n".join(partials), "partial summaries"),
    )
    if len(text) > _PART * _MAX_PARTS:
        result += f"\n\n(Only the first {_PART * _MAX_PARTS:,} characters were summarized.)"
    return result


@skill("compare_documents", "Compare two documents and list the differences.", CompareArgs)
async def compare_documents(ctx, args):
    ids = [i for i in (args.document_a, args.document_b) if i] or ctx.document_ids[:2]
    if len(ids) < 2:
        raise ValueError("Two documents are needed. Call list_documents to find the ids.")
    a = await asyncio.to_thread(repo.get_document, ctx.user, ids[0])
    b = await asyncio.to_thread(repo.get_document, ctx.user, ids[1])
    result = await ai_service.compare_texts(a["filename"], a["full_text"], b["filename"], b["full_text"])
    await asyncio.to_thread(comparisons_repo.save_comparison, ctx.user, a, b, result)
    try:  # also keep it under Reports (best effort: the comparison itself is already answered)
        await asyncio.to_thread(
            reports_repo.save_report, ctx.user, ctx.run_id,
            f"Comparison: {a['filename']} vs {b['filename']}", "comparison",
            _comparison_markdown(a["filename"], b["filename"], result), None, ctx.workspace_id,
        )
    except Exception:
        logger.exception("Could not save comparison report")
    shown = ""
    if result.get("rows"):  # shown to the user as a table they can download
        ctx.table = {"columns": ["aspect", a["filename"], b["filename"]], "rows": result["rows"]}
        shown = (
        "\n\n[A side-by-side comparison table is already shown to the user automatically under your message, "
        "and the comparison is saved under Reports. Do NOT write your own table. "
        "Reply with a short summary of the main differences only.]"
        if result.get("rows") else ""
    )
    return result["summary"] + "\n" + "\n".join(f"- {d}" for d in result["differences"]) + shown