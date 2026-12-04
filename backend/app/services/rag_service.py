"""OCR for images, scanned PDF pages and pictures embedded in documents, tuned for Nepali (Devanagari).

Primary engine : Gemini vision, with a Nepali-specific prompt.
Fallback engine: Tesseract (optional). Used if Gemini fails or returns nothing, and only if `pytesseract`
                 and the tesseract binary are installed. Language packs: nep (+ eng, hin).

What makes Nepali accurate here:
  * small / low-contrast pictures are upscaled and contrast-stretched before OCR;
  * the prompt forbids transliteration, translation and "fixing" Nepali into Hindi;
  * output is Unicode-normalised (NFC), stray invisible characters are removed;
  * PDFs whose text layer is a legacy font (Preeti, Kantipur ...) are detected so they can be OCR'd
    instead of indexing unreadable text like "g]kfnL".

All functions are blocking: call them from a worker thread (the upload route already does).
"""
import base64
import io
import logging
import re
import unicodedata

from langchain_core.messages import HumanMessage

from app.core.config import settings
from app.core.llm import llm

logger = logging.getLogger(__name__)

# Formats Gemini accepts directly. Everything else is converted to PNG first.
NATIVE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".heif": "image/heif",
}
# Formats Pillow can open and we convert to PNG.
CONVERT_EXTENSIONS = {".gif", ".bmp", ".tif", ".tiff", ".ico", ".tga", ".ppm", ".pgm", ".pbm", ".pcx"}
IMAGE_EXTENSIONS = set(NATIVE_MIME) | CONVERT_EXTENSIONS

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)

OCR_PROMPT = (
    "You are an expert OCR engine for Nepali (Devanagari), Hindi and English documents.\n"
    "Transcribe ALL text visible in this image exactly as written, in reading order.\n"
    "Rules:\n"
    "- Keep Devanagari as Devanagari Unicode. NEVER transliterate to Latin letters, NEVER translate, "
    "NEVER summarise or explain.\n"
    "- Keep every matra, anusvara (ं), chandrabindu (ँ), halanta (्) and conjunct (क्ष, त्र, ज्ञ, श्र) exactly as printed. "
    "Do not 'correct' Nepali spelling or turn Nepali words into Hindi words.\n"
    "- Keep digits in the script they are printed in (०१२३४५६७८९ stay Nepali digits, 0-9 stay Latin digits).\n"
    "- Keep the danda (।) as printed. Keep line breaks and paragraph breaks.\n"
    "- Render tables as rows with cells separated by ' | '. Handwriting and stamps count as text.\n"
    "- Text may be English, Nepali, Hindi or a mix of these; keep each part in its own language.\n"
    "If there is no readable text at all, reply with exactly: NO_TEXT"
)

DESCRIBE_PROMPT = (
    "Extract ALL text visible in this image exactly as written. It may be Nepali (Devanagari), Hindi or English: "
    "keep Devanagari as Devanagari Unicode, never transliterate or translate it, and keep every matra, conjunct "
    "and Nepali digit as printed. Keep line breaks and render tables as rows with ' | ' between cells. "
    "Then add a final line starting with 'Description:' that briefly describes the image. "
    "If there is no text, describe the image in detail instead."
)

# --------------------------------------------------------------------------
# Devanagari helpers
# --------------------------------------------------------------------------
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# zero-width space / BOM / word joiner / soft hyphen / bidi marks. ZWJ (200D) and ZWNJ (200C) are KEPT:
# they change how Devanagari conjuncts are drawn.
_INVISIBLE = re.compile(r"[\u200B\u2060\uFEFF\u00AD\u200E\u200F\u202A-\u202E]")
# characters models sometimes produce instead of the real danda
_FAKE_DANDA = re.compile(r"(?<=[\u0900-\u097F])\s*[|¦](?=\s|$)")


def devanagari_ratio(text: str) -> float:
    """Share of letters that are Devanagari (0.0 - 1.0)."""
    letters = [c for c in text if c.isalpha() or "\u0900" <= c <= "\u097F"]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "\u0900" <= c <= "\u097F") / len(letters)


def normalise_text(text: str) -> str:
    """Unicode-normalise OCR output so Nepali search and display behave."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    text = _INVISIBLE.sub("", text)
    text = _FAKE_DANDA.sub("।", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)              # collapse runs of spaces
    text = re.sub(r" +\n", "\n", text)               # trailing spaces
    text = re.sub(r"\n{3,}", "\n\n", text)           # max one blank line
    return text.strip()


# Legacy Nepali fonts (Preeti, Kantipur, Himali ...) store Devanagari as plain Latin letters and symbols,
# so a PDF text layer looks like "g]kfn ;/sf/". Words made of letters + these symbols are the giveaway.
_LEGACY_SYMBOL_WORD = re.compile(r"[A-Za-z]+[\[\]{};|\\/<>~`^][A-Za-z\[\]{};|\\/<>~`^]*|[;\[\]{}][A-Za-z]+")


def looks_like_legacy_nepali(text: str) -> bool:
    """True if extracted PDF text looks like a legacy-font (Preeti / Kantipur) Nepali text layer."""
    words = text.split()
    if len(words) < 8 or devanagari_ratio(text) > 0.2:
        return False
    odd = sum(1 for w in words if _LEGACY_SYMBOL_WORD.fullmatch(w.strip(".,:!?()\"'")))
    # real English almost never has ] [ { } ; inside words
    return odd / len(words) >= 0.18


# --------------------------------------------------------------------------
# Image helpers
# --------------------------------------------------------------------------
def _clean(content) -> str:
    if isinstance(content, list):
        content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return _THINK.sub("", content or "").strip()


def to_png(data: bytes) -> bytes:
    """Convert any Pillow-readable image (first frame) to PNG bytes."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as img:
        img.seek(0)
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "RGBA", "L"):
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()


def tiff_frames(data: bytes, limit: int) -> list[bytes]:
    """Every frame of a (multi-page) TIFF/GIF as PNG bytes, up to `limit` frames."""
    from PIL import Image, ImageSequence

    frames = []
    with Image.open(io.BytesIO(data)) as img:
        for i, frame in enumerate(ImageSequence.Iterator(img)):
            if i >= limit:
                break
            frame = frame.convert("RGB")
            out = io.BytesIO()
            frame.save(out, format="PNG")
            frames.append(out.getvalue())
    return frames


def normalise_image(data: bytes, ext: str) -> tuple[bytes, str]:
    """Returns (bytes, mime) that Gemini and browsers both understand."""
    ext = ext.lower()
    if ext in NATIVE_MIME:
        return data, NATIVE_MIME[ext]
    return to_png(data), "image/png"


def enhance_for_ocr(data: bytes, mime: str = "image/png") -> tuple[bytes, str]:
    """Make a picture easier to read: fix rotation, upscale small images, stretch contrast.

    Devanagari has thin top-lines (shirorekha) and small matras that vanish in low-resolution photos.
    Returns the original (bytes, mime) unchanged if Pillow cannot open it (e.g. HEIC without a plugin)
    or if nothing needs improving.
    """
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            changed = False
            w, h = img.size
            longest = max(w, h)

            target = settings.ocr_target_long_side
            if 0 < longest < target:                      # small image: upscale up to 3x
                scale = min(3.0, target / longest)
                img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
                changed = True
            elif longest > settings.ocr_max_long_side:    # huge photo: shrink (faster, cheaper, same accuracy)
                scale = settings.ocr_max_long_side / longest
                img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
                changed = True

            gray = ImageOps.grayscale(img)
            lo, hi = gray.getextrema()
            if hi - lo < 160:                              # washed out / dim: stretch the contrast
                img = ImageOps.autocontrast(gray, cutoff=1).convert("RGB")
                changed = True

            if not changed and mime == "image/png":
                return data, mime
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, format="PNG")
            return out.getvalue(), "image/png"
    except Exception:
        logger.debug("OCR image enhancement skipped", exc_info=True)
        return data, mime


# --------------------------------------------------------------------------
# Engines
# --------------------------------------------------------------------------
def _gemini(data: bytes, mime: str, prompt: str) -> str:
    b64 = base64.b64encode(data).decode()
    message = HumanMessage(content=[
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
    ])
    return _clean(llm.invoke([message]).content)


def _tesseract(data: bytes) -> str:
    """Tesseract with the Nepali model. `nep+eng` is best for Nepali documents; Hindi is only a last resort
    because mixing the hin and nep models makes Nepali spelling worse."""
    import pytesseract
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img)
        gray = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)
        w, h = gray.size
        if max(w, h) < 2200:                               # Tesseract likes ~300 dpi
            scale = min(3.0, 2200 / max(w, h))
            gray = gray.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
        config = "--oem 1 --psm 3 -c preserve_interword_spaces=1"
        for lang in ("nep+eng", "nep", "hin+eng", "eng"):
            try:
                text = pytesseract.image_to_string(gray, lang=lang, config=config)
                return text.strip()
            except pytesseract.TesseractError:             # language pack missing, try the next
                continue
    return ""


def ocr_image(data: bytes, mime: str = "image/png", describe: bool = False) -> str:
    """Text found in one image ("" if none). With describe=True a description is appended
    (used for standalone picture uploads). Never raises: failures are logged and give ""."""
    if not data or not settings.ocr_enabled:
        return ""

    data, mime = enhance_for_ocr(data, mime)
    prompt = DESCRIBE_PROMPT if describe else OCR_PROMPT
    try:
        text = _gemini(data, mime, prompt)
        if not describe and text.strip().upper() == "NO_TEXT":
            return ""
        text = normalise_text(text)
        if text:
            return text
    except Exception:
        logger.exception("Gemini OCR failed, trying Tesseract")

    try:
        return normalise_text(_tesseract(data))
    except ImportError:
        logger.warning("Tesseract fallback not installed (pip install pytesseract + tesseract-ocr-nep)")
    except Exception:
        logger.exception("Tesseract OCR failed")
    return ""