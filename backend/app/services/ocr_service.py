"""OCR for images, scanned PDF pages and pictures embedded in documents.

Primary engine : Gemini vision (already used by the project; reads English, Nepali and Hindi well).
Fallback engine: Tesseract (optional). Used only if Gemini fails and `pytesseract` + the
                 tesseract binary are installed. Language packs: eng, nep, hin.

All functions are blocking: call them from a worker thread (the upload route already does).
"""
import base64
import io
import logging
import re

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
    "Transcribe ALL text visible in this image exactly as written, in reading order. "
    "The text may be English, Nepali (Devanagari), Hindi or a mix. Keep line breaks. "
    "Render tables as rows with cells separated by ' | '. Do not translate, summarise or explain. "
    "If there is no readable text at all, reply with exactly: NO_TEXT"
)

DESCRIBE_PROMPT = (
    "Extract ALL text visible in this image exactly as written (it may be Nepali, Hindi or English). "
    "Then add a final line starting with 'Description:' that briefly describes the image. "
    "If there is no text, describe the image in detail instead."
)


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


def _gemini(data: bytes, mime: str, prompt: str) -> str:
    b64 = base64.b64encode(data).decode()
    message = HumanMessage(content=[
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
    ])
    return _clean(llm.invoke([message]).content)


def _tesseract(data: bytes) -> str:
    import pytesseract
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        img = img.convert("RGB")
        try:
            text = pytesseract.image_to_string(img, lang="eng+nep+hin")
        except pytesseract.TesseractError:  # language pack missing
            text = pytesseract.image_to_string(img, lang="eng")
    return text.strip()


def ocr_image(data: bytes, mime: str = "image/png", describe: bool = False) -> str:
    """Text found in one image ("" if none). With describe=True a description is appended
    (used for standalone picture uploads). Never raises: failures are logged and give ""."""
    if not data or not settings.ocr_enabled:
        return ""

    prompt = DESCRIBE_PROMPT if describe else OCR_PROMPT
    try:
        text = _gemini(data, mime, prompt)
        if not describe and text.strip().upper() == "NO_TEXT":
            return ""
        if text:
            return text
    except Exception:
        logger.exception("Gemini OCR failed, trying Tesseract")

    try:
        return _tesseract(data)
    except ImportError:
        logger.warning("Tesseract fallback not installed (pip install pytesseract + tesseract-ocr)")
    except Exception:
        logger.exception("Tesseract OCR failed")
    return ""