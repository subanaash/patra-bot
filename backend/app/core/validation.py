"""Shared input validation for the API layer.

Small, dependency-free building blocks that every request model and route parameter can reuse, so the rules
live in one place:

  * text    -> line() / block(): strips whitespace and control characters (a NUL character makes Postgres fail
               with a 500), enforces min/max length.
  * ids     -> Id (request bodies), PATH_ID_PATTERN / ID_PATTERN (route and query parameters).
  * email   -> Email: trimmed, lower-cased, shape-checked, max 254 characters.
  * choices -> choice(): one value from a fixed list (roles, visibility, modes ...).
  * language-> LanguageCode (en/ne/hi) and LanguageOrAuto; accepts "ne-NP", "Nepali", "np" ... and normalises.
  * JSON    -> bounded_json() / check_json(): caps the size, depth and key length of free-form objects.

Invalid input is answered with 422 and a message naming the field (FastAPI does this for pydantic errors).
"""
import json
import re
from typing import Annotated, Any, Iterable

from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BeforeValidator, Field

# A whole request body may not be larger than this (uploads are limited to 20 MB, plus form overhead).
MAX_BODY_BYTES = 25 * 1024 * 1024

# Letters, digits, "-" and "_" only: covers UUIDs, the "default" workspace and client-generated chat ids.
ID_PATTERN = r"^[A-Za-z0-9_-]+$"

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---- text ---------------------------------------------------------------------------------------


def _clean_line(value):
    """One line: control characters removed, all whitespace (including line breaks) collapsed to single spaces."""
    if not isinstance(value, str):
        return value
    return " ".join(_CONTROL_CHARS.sub("", value).split())


def _clean_block(value):
    """Several lines: control characters removed (new lines and tabs stay), outer whitespace trimmed."""
    if not isinstance(value, str):
        return value
    return _CONTROL_CHARS.sub("", value).strip()


def line(min_length: int = 0, max_length: int = 200):
    """A single-line text field (names, titles, labels)."""
    return Annotated[str, BeforeValidator(_clean_line), Field(min_length=min_length, max_length=max_length)]


def block(min_length: int = 0, max_length: int = 5000):
    """A multi-line text field (messages, descriptions, instructions)."""
    return Annotated[str, BeforeValidator(_clean_block), Field(min_length=min_length, max_length=max_length)]


# ---- ids ----------------------------------------------------------------------------------------


def _strip(value):
    return value.strip() if isinstance(value, str) else value


# For request bodies. (For URL path / query parameters use ID_PATTERN with fastapi's Path() / Query().)
Id = Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=64, pattern=ID_PATTERN)]
LongId = Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=100, pattern=ID_PATTERN)]


# ---- email --------------------------------------------------------------------------------------


def _email(value):
    if not isinstance(value, str):
        raise ValueError("Enter a valid email address.")
    value = _clean_line(value).lower()
    local, _, _domain = value.partition("@")
    if len(value) > 254 or len(local) > 64 or not _EMAIL.match(value):
        raise ValueError("Enter a valid email address.")
    return value


Email = Annotated[str, BeforeValidator(_email)]


# ---- fixed choices ------------------------------------------------------------------------------


def choice(label: str, options: Iterable[str]):
    """One of a fixed list of values. Case and surrounding spaces are ignored; the clean value is kept."""
    allowed = tuple(options)

    def _check(value):
        if not isinstance(value, str):
            raise ValueError(f"{label} must be one of: {', '.join(allowed)}.")
        value = value.strip().lower()
        if value not in allowed:
            raise ValueError(f"{label} must be one of: {', '.join(allowed)}.")
        return value

    return Annotated[str, BeforeValidator(_check)]


# ---- language -----------------------------------------------------------------------------------


def _language(value):
    if not isinstance(value, str):
        raise ValueError("Language must be English (en), Nepali (ne) or Hindi (hi).")
    raw = value.strip()
    if len(raw) > 20:
        raise ValueError("Language must be English (en), Nepali (ne) or Hindi (hi).")
    from app.agent.harness.prompts import normalize_language   # imported here to avoid a circular import

    code = normalize_language(raw)
    if code == "auto" and raw.lower() not in ("", "auto"):
        raise ValueError("Language must be English (en), Nepali (ne) or Hindi (hi).")
    return code


def _not_auto(code: str) -> str:
    if code == "auto":
        raise ValueError("Choose English (en), Nepali (ne) or Hindi (hi).")
    return code


LanguageOrAuto = Annotated[str, BeforeValidator(_language)]                      # en | ne | hi | auto
LanguageCode = Annotated[str, BeforeValidator(_language), AfterValidator(_not_auto)]   # en | ne | hi

# For multipart form fields, where only a plain pattern can be used: "ne", "hi-IN", "en_US", "auto"
LANG_FORM_PATTERN = r"^[A-Za-z]{2,4}([-_][A-Za-z0-9]{2,8})?$"


# ---- free-form JSON -----------------------------------------------------------------------------


def _walk(value: Any, depth: int, max_depth: int) -> None:
    if depth > max_depth:
        raise ValueError(f"Too deeply nested (max {max_depth} levels).")
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("Text may not contain NUL characters.")
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 100 or "\x00" in key:
                raise ValueError("Keys must be text of at most 100 characters.")
            _walk(item, depth + 1, max_depth)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _walk(item, depth + 1, max_depth)


def check_json(value: Any, max_bytes: int = 16_000, max_depth: int = 6) -> Any:
    """Raises ValueError if the value is too big, too deep, or holds NUL characters. Returns it unchanged."""
    if value is None:
        return value
    _walk(value, 0, max_depth)
    try:
        size = len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        raise ValueError("Must be plain JSON data.")
    if size > max_bytes:
        raise ValueError(f"Too large (max {max_bytes // 1000} KB).")
    return value


def bounded_json(max_bytes: int = 16_000, max_depth: int = 6) -> AfterValidator:
    """Use inside Annotated[...] for free-form objects: Annotated[dict[str, Any], bounded_json(8_000)]."""
    return AfterValidator(lambda v: check_json(v, max_bytes, max_depth))


# ---- whole-request size ---------------------------------------------------------------------------


class BodySizeLimitMiddleware:
    """Answers 413 when a request announces (Content-Length) a body larger than max_bytes, before reading it."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            for name, raw in scope.get("headers", []):
                if name == b"content-length":
                    try:
                        too_big = int(raw) > self.max_bytes
                    except ValueError:
                        too_big = True
                    if too_big:
                        response = JSONResponse({"detail": "The request is too large."}, status_code=413)
                        await response(scope, receive, send)
                        return
        await self.app(scope, receive, send)