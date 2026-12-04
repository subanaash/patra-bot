"""Output validation and sensitive-data detection for Patra Bot.

WHAT THIS ADDS (prompt_guard.py already cleans injection tricks and system-prompt leaks)
    1. Structure     the answer is never empty, has no hidden characters, no endless repetition, no unclosed code
                     block, and is not longer than OUTPUT_MAX_CHARS. The table and images that go to the browser
                     have the shape the page expects.
    2. Secrets       API keys, tokens, private keys, passwords in "password = ..." lines, database URLs with a
                     password, and the exact secrets this server is configured with (never allowed in an answer).
    3. Personal data card numbers (Luhn + issuer prefix), US SSN, Aadhaar (Verhoeff), IBAN (mod 97) are "high risk".
                     E-mail addresses and phone numbers are "contact" data: legitimate in most business answers, so
                     they are off by default.
    4. Outbound      an e-mail or calendar event the AI prepares is checked too (check_outbound): a secret or a
                     high-risk number in it blocks the action, because once it is sent it cannot be taken back.

POLICY (settings, see config.py)
    output_secret_action        mask | flag | off     default mask
    output_pii_action           mask | flag | off     default mask   (high-risk personal data)
    output_contact_pii_action   mask | flag | off     default off    (e-mail addresses, phone numbers)
    "mask" replaces the value with [redacted: kind]; "flag" only reports it; "off" does not look for it.

NOTHING HERE STORES THE VALUE. Reports contain kinds and counts only, so the audit log never becomes a second
copy of the secrets it detected.

Limits (be honest about them): these are pattern checks. A secret that the model spells out in pieces, encodes
(base64, hex) or writes in words is not recognised. Detection of "password = value" lines is a heuristic.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.core.config import settings
from app.core.prompt_guard import strip_hidden

logger = logging.getLogger(__name__)

EMPTY_REPLY = "I could not produce an answer. Please try again."
SANITIZED_NOTE = "\n\n_Note: some sensitive information was removed from this answer._"
TRUNCATED_NOTE = "\n\n_(The answer was shortened because it was too long.)_"

SECRET, PII_HIGH, PII_CONTACT = "secret", "pii_high", "pii_contact"


# ---------------------------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Detection:
    kind: str          # e.g. "api_key", "credit_card"
    category: str      # SECRET | PII_HIGH | PII_CONTACT
    start: int
    end: int


@dataclass
class OutputReport:
    text: str = ""
    structure_issues: list[str] = field(default_factory=list)   # e.g. "empty", "too_long"
    found: dict[str, int] = field(default_factory=dict)         # kind -> how many were seen (any action)
    masked: dict[str, int] = field(default_factory=dict)        # kind -> how many were replaced

    @property
    def changed(self) -> bool:
        return bool(self.masked or self.structure_issues)

    @property
    def significant(self) -> bool:
        """Worth an audit row."""
        return bool(self.found or self.structure_issues)

    def detail(self) -> dict:
        """Safe to store: kinds and counts only, never the values."""
        return {"structure": self.structure_issues, "found": self.found, "masked": self.masked}


# ---------------------------------------------------------------------------------------------
# Settings helpers
# ---------------------------------------------------------------------------------------------

_ACTIONS = ("mask", "flag", "off")


def _action(name: str, default: str) -> str:
    value = str(getattr(settings, name, default) or default).strip().lower()
    return value if value in _ACTIONS else default


def enabled() -> bool:
    return bool(getattr(settings, "output_validation", True))


def _policy() -> dict[str, str]:
    if not enabled():
        return {SECRET: "off", PII_HIGH: "off", PII_CONTACT: "off"}
    return {
        SECRET: _action("output_secret_action", "mask"),
        PII_HIGH: _action("output_pii_action", "mask"),
        PII_CONTACT: _action("output_contact_pii_action", "off"),
    }


# ---------------------------------------------------------------------------------------------
# Checksums (they keep random digit strings from being reported as cards, IBANs, Aadhaar numbers)
# ---------------------------------------------------------------------------------------------

def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        n = ord(ch) - 48
        if flip:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        flip = not flip
    return total % 10 == 0


_CARD_PREFIX = re.compile(
    r"^(?:4\d{12}(?:\d{3}){0,2}"                    # Visa
    r"|5[1-5]\d{14}|2(?:2[2-9]\d|[3-6]\d\d|7[01]\d|720)\d{12}"   # Mastercard
    r"|3[47]\d{13}"                                  # American Express
    r"|6(?:011|5\d\d)\d{12}"                         # Discover
    r"|3(?:0[0-5]|[68]\d)\d{11,12}"                  # Diners
    r"|35(?:2[89]|[3-8]\d)\d{12}"                    # JCB
    r"|62\d{14,17}"                                  # UnionPay
    r"|(?:60|65|81|82|508)\d{13,14})$"               # RuPay
)
_TEST_CARDS = frozenset({
    "4111111111111111", "4242424242424242", "4012888888881881", "5555555555554444", "5105105105105100",
    "378282246310005", "371449635398431", "6011111111111117", "3530111333300000", "30569309025904",
})

# Verhoeff (Aadhaar)
_V_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_V_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _verhoeff(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _V_D[c][_V_P[i % 8][ord(ch) - 48]]
    return c == 0


def _iban_ok(value: str) -> bool:
    s = value.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


# ---------------------------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"(?:x{3,}|\*{3,}|\.{3,}|your[_-]|<[^>]+>|\$\{|\{\{|example|changeme|placeholder|redacted)", re.I)

# (kind, pattern, group holding the secret). Group 0 = the whole match.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern, int], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----(?:.*?-----END (?:[A-Z]+ )?PRIVATE KEY-----)?", re.S), 0),
    ("api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), 0),                         # Google
    ("api_key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}"), 0),             # OpenAI / Anthropic style
    ("api_key", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}"), 0),
    ("api_key", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), 0),                     # Slack
    ("api_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),                       # AWS access key id
    ("api_key", re.compile(r"\bGOCSPX-[A-Za-z0-9_\-]{20,}"), 0),                        # Google OAuth client secret
    ("api_key", re.compile(r"\b(?:sk|rk|pk)_live_[A-Za-z0-9]{16,}\b"), 0),              # Stripe live keys
    ("token", re.compile(r"\bya29\.[A-Za-z0-9_\-]{20,}"), 0),                           # Google access token
    ("token", re.compile(r"(?<![\w/])1//[A-Za-z0-9_\-]{30,}"), 0),                      # Google refresh token
    ("token", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), 0),   # JWT
    ("token", re.compile(r"(?i)\bBearer\s+([A-Za-z0-9_\-.=]{20,})"), 1),
    ("db_password", re.compile(r"\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@]+:([^\s@/]{3,})@[^\s/]+"), 1),
)

# "password: Tr0ub4dor&3", "api_key = abc123..." : only the value is replaced.
_ASSIGNMENT = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passphrase|secret|api[_\- ]?key|access[_\-]?token|auth[_\-]?token|"
    r"client[_\-]?secret|private[_\-]?key|secret[_\-]?key)\b[\"']?\s*[:=]\s*[\"']?([^\s\"',;<>]{8,})"
)


def _looks_like_secret_value(value: str) -> bool:
    if _PLACEHOLDER.search(value) or re.match(r"[\w.]+[\[(]", value):
        return False                                    # placeholder, or code that READS a secret (os.environ[...])
    classes = sum([
        bool(re.search(r"[a-z]", value)), bool(re.search(r"[A-Z]", value)),
        bool(re.search(r"\d", value)), bool(re.search(r"[^\w.\-]", value)),
    ])
    return classes >= 2 and (bool(re.search(r"\d", value)) or classes >= 3)


_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,4}){2,4}|9[78]\d{8})(?!\w)")
_SSN = re.compile(r"(?<![\d-])(\d{3})-(\d{2})-(\d{4})(?![\d-])")
_CARD = re.compile(r"(?<![\d-])(?:\d[ \-]?){12,18}\d(?![\d-])")
_AADHAAR = re.compile(r"(?<![\d-])\d{4}[ \-]\d{4}[ \-]\d{4}(?![\d-])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
_EXAMPLE_DOMAINS = ("example.com", "example.org", "example.net", "test.com", "localhost")


def configured_secrets(guard=None) -> list[str]:
    """Exact values this server must never print: its own keys, the DB password and this run's canary."""
    values = [
        getattr(settings, name, "") for name in
        ("google_api_key", "reader_secret", "token_encryption_key", "google_client_secret", "pollinations_api_key")
    ]
    try:
        password = urlsplit(getattr(settings, "database_url", "") or "").password
    except ValueError:
        password = None
    values.append(password or "")
    if guard is not None:
        values.append(getattr(guard, "canary", ""))
    return sorted({v for v in values if isinstance(v, str) and len(v) >= 8}, key=len, reverse=True)


def detect(text: str, *, guard=None, user_text: str | None = None) -> list[Detection]:
    """All sensitive spans in `text`, according to the policy. Values the user typed themselves are allowed."""
    policy = _policy()
    typed = user_text if user_text is not None else getattr(guard, "user_text", "") or ""
    found: list[Detection] = []

    def add(kind: str, category: str, start: int, end: int, *, allow_typed: bool = True) -> None:
        if policy[category] == "off" or start >= end:
            return
        if allow_typed and typed and text[start:end] in typed:
            return
        found.append(Detection(kind, category, start, end))

    if policy[SECRET] != "off":
        for secret in configured_secrets(guard):          # never allowed, even if the user typed it
            pos = text.find(secret)
            while pos != -1:
                add("configured_secret", SECRET, pos, pos + len(secret), allow_typed=False)
                pos = text.find(secret, pos + len(secret))
        for kind, pattern, group in _SECRET_PATTERNS:
            for m in pattern.finditer(text):
                if "EXAMPLE" in m.group(0).upper():
                    continue
                add(kind, SECRET, m.start(group), m.end(group))
        for m in _ASSIGNMENT.finditer(text):
            if _looks_like_secret_value(m.group(1)):
                add("password", SECRET, m.start(1), m.end(1))

    if policy[PII_HIGH] != "off":
        for m in _CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if (13 <= len(digits) <= 19 and digits not in _TEST_CARDS and len(set(digits)) > 2
                    and _CARD_PREFIX.match(digits) and _luhn(digits)):
                add("credit_card", PII_HIGH, m.start(), m.end())
        for m in _SSN.finditer(text):
            area, group, serial = m.groups()
            if area not in ("000", "666") and not area.startswith("9") and group != "00" and serial != "0000" \
                    and m.group(0) not in ("123-45-6789", "078-05-1120"):
                add("us_ssn", PII_HIGH, m.start(), m.end())
        for m in _AADHAAR.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if digits[0] in "23456789" and _verhoeff(digits):
                add("aadhaar", PII_HIGH, m.start(), m.end())
        for m in _IBAN.finditer(text):
            try:
                if _iban_ok(m.group(0)):
                    add("iban", PII_HIGH, m.start(), m.end())
            except ValueError:
                continue

    if policy[PII_CONTACT] != "off":
        for m in _EMAIL.finditer(text):
            if not m.group(0).lower().endswith(_EXAMPLE_DOMAINS):
                add("email_address", PII_CONTACT, m.start(), m.end())
        for m in _PHONE.finditer(text):
            if len(re.sub(r"\D", "", m.group(0))) >= 9:
                add("phone_number", PII_CONTACT, m.start(), m.end())

    return _resolve_overlaps(found)


def _resolve_overlaps(found: list[Detection]) -> list[Detection]:
    """When two detections overlap (a key inside a 'password = ...' value) keep the earlier, longer one."""
    out: list[Detection] = []
    for d in sorted(found, key=lambda d: (d.start, -(d.end - d.start))):
        if out and d.start < out[-1].end:
            continue
        out.append(d)
    return out


def _label(kind: str) -> str:
    return f"[redacted: {kind.replace('_', ' ')}]"


def scrub(text: str, *, guard=None, user_text: str | None = None) -> tuple[str, list[Detection], list[Detection]]:
    """Returns (text with the 'mask' detections replaced, every detection, the ones replaced)."""
    detections = detect(text, guard=guard, user_text=user_text)
    policy = _policy()
    to_mask = [d for d in detections if policy[d.category] == "mask"]
    if not to_mask:
        return text, detections, []
    out, pos = [], 0
    for d in to_mask:
        out.append(text[pos:d.start])
        out.append(_label(d.kind))
        pos = d.end
    out.append(text[pos:])
    return "".join(out), detections, to_mask


def _count(report: OutputReport, detections: list[Detection], masked: list[Detection]) -> None:
    for d in detections:
        report.found[d.kind] = report.found.get(d.kind, 0) + 1
    for d in masked:
        report.masked[d.kind] = report.masked.get(d.kind, 0) + 1


# ---------------------------------------------------------------------------------------------
# 1. Structure
# ---------------------------------------------------------------------------------------------

_FENCE = re.compile(r"^\s{0,3}(```|~~~)", re.M)


def _collapse_repetition(text: str) -> tuple[str, bool]:
    """Stops a model that got stuck: the same line 8+ times in a row, or one phrase repeated 10+ times."""
    changed = False

    lines, out, run = text.split("\n"), [], 0
    for i, line in enumerate(lines):
        same = i > 0 and line.strip() and line.strip() == lines[i - 1].strip() and re.search(r"\w", line)
        run = run + 1 if same else 1
        if run > 3 and same:
            changed = True
            if run == 4:
                out.append("…")
            continue
        out.append(line)
    text = "\n".join(out)

    def phrase(m: re.Match) -> str:
        nonlocal changed
        unit = m.group(1)
        if not re.search(r"\w", unit):
            return m.group(0)                      # "----------" or "||||" is formatting, not a loop
        changed = True
        return unit * 2 + "…"

    return re.sub(r"(.{2,60}?)\1{9,}", phrase, text, flags=re.S), changed


def validate_structure(text: str) -> tuple[str, list[str]]:
    """Makes the text safe and sensible to show. Returns (text, issues)."""
    issues: list[str] = []
    raw = text if isinstance(text, str) else ("" if text is None else str(text))
    clean = strip_hidden(raw)
    if clean != raw:
        issues.append("hidden_characters")
    clean = clean.strip()
    if not clean:
        return EMPTY_REPLY, [*issues, "empty"]

    clean, looped = _collapse_repetition(clean)
    if looped:
        issues.append("repetition")

    limit = int(getattr(settings, "output_max_chars", 0) or 0)
    if limit and len(clean) > limit:
        cut = clean[:limit]
        boundary = max(cut.rfind("\n\n"), cut.rfind(". "))
        clean = (cut[:boundary] if boundary > limit * 0.6 else cut).rstrip() + TRUNCATED_NOTE
        issues.append("too_long")

    if len(_FENCE.findall(clean)) % 2 == 1:      # an odd number of fences: a code block was left open
        fence = _FENCE.findall(clean)[-1]
        clean = clean.rstrip() + f"\n{fence}"
        issues.append("unclosed_code_fence")
    return clean, issues


# ---------------------------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------------------------

def check_answer(text: str, guard=None) -> OutputReport:
    """Structure first, then sensitive data. Never raises: a failure here must not lose the answer."""
    report = OutputReport()
    if not enabled():
        report.text = text if isinstance(text, str) else ""
        return report
    try:
        clean, report.structure_issues = validate_structure(text)
        if clean == EMPTY_REPLY:
            report.text = clean
            return report
        scrubbed, detections, masked = scrub(clean, guard=guard)
        _count(report, detections, masked)
        if masked:
            scrubbed += SANITIZED_NOTE
        report.text = scrubbed
    except Exception:
        logger.exception("Output check failed")
        report.text = text if isinstance(text, str) and text.strip() else EMPTY_REPLY
    return report


# ---------------------------------------------------------------------------------------------
# What goes to the browser besides the text: the table and the images
# ---------------------------------------------------------------------------------------------

def check_table(table, guard=None) -> tuple[dict | None, OutputReport]:
    """The table must be {columns: [str], rows: [[str]]} with equal row lengths. Cells are scanned too."""
    report = OutputReport()
    if not table:
        return None, report
    if not enabled():
        return table, report
    if not isinstance(table, dict) or not isinstance(table.get("columns"), list) or not isinstance(table.get("rows"), list):
        report.structure_issues.append("table_invalid")
        return None, report
    try:
        columns = [str(c) for c in table["columns"]]
        width = len(columns)
        if not width:
            report.structure_issues.append("table_invalid")
            return None, report
        rows = []
        for row in table["rows"]:
            cells = [("" if c is None else str(c)) for c in (row if isinstance(row, (list, tuple)) else [row])]
            if len(cells) != width:
                report.structure_issues.append("table_ragged_rows")
                cells = (cells + [""] * width)[:width]
            rows.append(cells)
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                row[c], detections, masked = scrub(cell, guard=guard)
                _count(report, detections, masked)
        report.structure_issues = sorted(set(report.structure_issues))
        return {**table, "columns": columns, "rows": rows}, report
    except Exception:
        logger.exception("Table check failed")
        report.structure_issues.append("table_invalid")
        return None, report


def check_images(images) -> tuple[list[dict], list[str]]:
    """Keeps only entries the page can fetch: {id, prompt}."""
    good, issues = [], []
    if not enabled():
        return list(images or []), issues
    for item in images or []:
        if isinstance(item, dict) and item.get("id"):
            good.append(item)
        else:
            issues.append("image_invalid")
    return good, sorted(set(issues))


# ---------------------------------------------------------------------------------------------
# Outbound actions (e-mail, calendar)
# ---------------------------------------------------------------------------------------------

def check_outbound(fields: dict[str, str], guard=None) -> str | None:
    """Returns a message when a prepared e-mail / event must NOT be created, else None.

    Blocks instead of masking: a silently altered e-mail would be approved without anyone noticing.
    Contact data (addresses, phone numbers) is normal in outbound text and is never checked here.
    Values the user typed in this chat are allowed."""
    blocked: dict[str, int] = {}
    typed = getattr(guard, "user_text", "") or ""
    for value in fields.values():
        for d in detect(str(value or ""), guard=guard, user_text=typed):
            if d.category in (SECRET, PII_HIGH):
                blocked[d.kind] = blocked.get(d.kind, 0) + 1
    if not blocked:
        return None
    kinds = ", ".join(sorted(k.replace("_", " ") for k in blocked))
    return (
        f"it contains sensitive data ({kinds}) that the user did not type in this chat. "
        "Remove it and prepare the message again, or ask the user to confirm what should be included"
    )