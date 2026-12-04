"""LLM helpers shared by the API routes and the graph agents."""
import json
import re

from app.core.config import settings
from app.core.llm import llm

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)

LANG_NAMES = {
    "en": "English",
    "ne": "Nepali (नेपाली)",
    "hi": "Hindi (हिन्दी)",
    "auto": "the detected language",
}


def clean(text: str) -> str:
    return _THINK.sub("", text or "").strip()


async def ask(system: str, user: str, history: list[dict] | None = None) -> str:
    messages = [("system", system)]
    for m in (history or [])[-6:]:
        role = "human" if m.get("role") == "user" else "ai"
        messages.append((role, str(m.get("content", ""))))
    messages.append(("human", user))

    result = await llm.ainvoke(messages)

    content = result.content
    if isinstance(content, list):  # some responses come back as text blocks
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    return clean(content)


async def answer_from_context(question: str, hits: list[dict], history: list[dict] | None = None) -> str:
    context = "\n\n".join(
        f"[{i}] ({h['filename']}{', page ' + str(h['page']) if h['page'] else ''})\n{h['text']}"
        for i, h in enumerate(hits, start=1)
    )
    system = (
        "You are Patra Bot, a document assistant. Answer the question using ONLY the "
        "numbered context passages below.\n"
        "- Do not mention passage numbers and do not write citations like [1].\n"
        "- If the answer is not in the context, say clearly that you could not find it "
        "in the uploaded documents. Do not guess.\n"
        "- Reply in the script of the question: Devanagari question -> reply in Devanagari (Nepali or Hindi); "
        "question in English/Latin letters -> reply in English, even if the words are romanized Nepali or Hindi.\n\n"
        f"CONTEXT:\n{context}"
    )
    return await ask(system, question, history)


async def translate_text(text: str, source: str, target: str) -> str:
    src = LANG_NAMES.get(source, source)
    tgt = LANG_NAMES.get(target, target)
    system = (
        f"You are a professional translator. Translate the user's text from {src} to {tgt}. "
        "Keep the meaning, tone and formatting. Output ONLY the translation, nothing else."
    )
    return await ask(system, text)


async def compare_texts(name_a: str, text_a: str, name_b: str, text_b: str) -> dict:
    limit = 6000
    system = (
        "You compare two documents. Reply with JSON only, in exactly this shape: "
        '{"summary": "2-3 sentence overview of how they differ", '
        '"differences": ["short bullet", "short bullet"], '
        '"rows": [["aspect", "what document A says", "what document B says"]]}. '
        "Give 4 to 10 rows in rows, one per aspect compared. "
        "Mention concrete differences in content, numbers, dates and wording."
    )
    user = (
        f"DOCUMENT A ({name_a}):\n{text_a[:limit]}\n\n"
        f"DOCUMENT B ({name_b}):\n{text_b[:limit]}"
    )
    raw = await ask(system, user)

    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            return {
                "summary": str(data.get("summary", "")),
                "differences": [str(d) for d in data.get("differences", [])],
                "rows": [[str(v) for v in r][:3] for r in data.get("rows", []) if isinstance(r, list) and len(r) >= 3],
            }
        except json.JSONDecodeError:
            pass
    return {"summary": raw, "differences": []}


def read_image(file_bytes: bytes, extension: str) -> str:
    """OCR + description of an image (Nepali-tuned, see ocr_service). Blocking; runs in a thread."""
    from app.services import ocr_service

    image_bytes, mime = ocr_service.normalise_image(file_bytes, extension)
    return ocr_service.ocr_image(image_bytes, mime, describe=True)


async def extract_table(text: str, record_type: str, columns: str = "") -> dict:
    hint = columns or "the 3 to 8 most useful columns for this document"
    system = (
        "You extract structured data from a document into a table. Reply with JSON only, "
        'in exactly this shape: {"columns": ["col1", "col2"], "rows": [["v1", "v2"]]}. '
        f"Use these columns: {hint}. Use English snake_case column names. "
        "Only include facts written in the document. Use an empty string for a missing value. "
        "Never invent rows."
    )
    raw = await ask(system, text[:12000])
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return {"columns": [], "rows": []}
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {"columns": [], "rows": []}
    columns = [str(c) for c in data.get("columns", [])]
    rows = [[str(v) for v in row][: len(columns)] for row in data.get("rows", []) if isinstance(row, list)]
    return {"columns": columns, "rows": rows}