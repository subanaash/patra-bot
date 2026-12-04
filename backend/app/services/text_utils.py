"""Small text helpers shared by the OCR and voice services."""
import re
import unicodedata

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
# Zero-width space and BOM are junk. ZWJ (U+200D) and ZWNJ (U+200C) are NOT removed,
# because Devanagari conjuncts and half-forms depend on them.
_JUNK = re.compile(r"[\u200b\ufeff]")


def normalise_text(text: str) -> str:
    """Clean model output: strip <think> blocks, apply Unicode NFC, tidy whitespace."""
    text = _THINK.sub("", text or "")
    text = unicodedata.normalize("NFC", text)
    text = _JUNK.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)        # collapse runs of spaces/tabs
    text = re.sub(r"\n{3,}", "\n\n", text)     # at most one blank line
    return text.strip()