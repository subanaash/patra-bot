"""SQL safety checks for model-written queries (no extra packages).

The query is split into tokens (the way PostgreSQL reads it) and checked against an ALLOW-list:
  * one statement, SELECT / WITH ... SELECT only
  * no comments, dollar-quoting, E'..' strings, U&".." identifiers, parameters
  * only functions from ALLOWED_FUNCTIONS (so pg_sleep, query_to_xml, set_config, dblink... can never run)
  * no system catalogs, no schema-qualified relations, no regclass-style casts
  * every table after FROM / JOIN must be one of the workspace's spreadsheet tables (or a WITH name)
  * size limits: length, tokens, nesting, joins

This is the FIRST layer. The real boundary is the database: a read-only role that can only see its own
department's tables, a read-only transaction and a statement timeout (see core/db.py and sql_service.py).
"""
import re
from dataclasses import dataclass

MAX_QUERY_CHARS = 4000
MAX_TOKENS = 1500
MAX_DEPTH = 8
MAX_JOINS = 6


class SQLValidationError(ValueError):
    """The query is not allowed. `code` is a short machine-readable reason (used in the audit log)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Token:
    kind: str    # word | qident | string | number | op | punct
    value: str   # words are lower-cased; quoted identifiers keep their text without the quotes


_DATASET_TABLE = re.compile(r"^ds_[0-9a-f]{12}$")

# Words that may never appear (as bare words) anywhere in the query.
FORBIDDEN_WORDS = frozenset("""
insert update delete drop alter create grant revoke truncate copy set reset call do execute prepare deallocate
declare fetch move listen notify unlisten vacuum analyze analyse explain cluster reindex refresh discard load
lock begin commit rollback savepoint release start abort checkpoint comment security import merge
into recursive lateral
current_user session_user user current_role current_catalog current_schema current_database
regclass regproc regprocedure regoper regoperator regnamespace regtype regrole regconfig regdictionary
""".split())

# Words that may be followed by "(" without being a function call.
_STRUCTURAL = frozenset("""
select from where and or not in exists any all some on using as join inner left right full outer cross natural
group by order having limit offset union intersect except with values over filter within partition rows range
when then else case between like ilike similar is distinct end by asc desc nulls first last using materialized
""".split())

# Functions the model may call. Everything else (including every pg_* function) is refused.
ALLOWED_FUNCTIONS = frozenset("""
count sum avg min max stddev stddev_pop stddev_samp variance var_pop var_samp string_agg array_agg bool_and bool_or every
percentile_cont percentile_disc
row_number rank dense_rank percent_rank cume_dist ntile lag lead first_value last_value nth_value
abs round ceil ceiling floor trunc mod power sqrt sign greatest least coalesce nullif div cast
lower upper length char_length character_length trim ltrim rtrim btrim substring substr left right replace
concat concat_ws split_part initcap position strpos reverse starts_with
date_trunc date_part extract age now to_char to_date make_date date
numeric decimal varchar char character timestamp timestamptz time interval text int integer bigint float double real
""".split())

# Functions whose parentheses may contain the word FROM (so "FROM" there is not a table reference).
_FROM_INSIDE = frozenset({"extract", "substring", "trim", "ltrim", "rtrim", "btrim", "overlay", "position"})

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_OPS = "+-*/%^<>=!~|&#@:."


def tokenize(text: str) -> list[Token]:
    if len(text) > MAX_QUERY_CHARS:
        raise SQLValidationError("too_long", "That query is too long.")
    if "\x00" in text or any(ord(c) < 32 and c not in "\t\n\r" for c in text):
        raise SQLValidationError("control_chars", "That query contains characters that are not allowed.")
    tokens: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif text.startswith("--", i) or text.startswith("/*", i):
            raise SQLValidationError("comment", "SQL comments are not allowed.")
        elif c == ";":
            raise SQLValidationError("multi_statement", "Only one plain SELECT query is allowed.")
        elif c == "$":
            raise SQLValidationError("dollar", "Dollar-quoting and parameters are not allowed.")
        elif c == "'":
            j = i + 1
            while True:
                if j >= n:
                    raise SQLValidationError("unterminated", "That query has an unclosed quote.")
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    break
                if text[j] == "\\":
                    raise SQLValidationError("backslash", "Backslashes in text values are not allowed.")
                j += 1
            tokens.append(Token("string", text[i + 1:j]))
            i = j + 1
        elif c == '"':
            j, buf = i + 1, []
            while True:
                if j >= n:
                    raise SQLValidationError("unterminated", "That query has an unclosed quote.")
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            name = "".join(buf)
            if not name:
                raise SQLValidationError("empty_ident", "That query has an empty name.")
            tokens.append(Token("qident", name))
            i = j + 1
        elif c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()):
            m = _NUMBER.match(text, i)
            tokens.append(Token("number", m.group()))
            i = m.end()
        elif c.isalpha() or c == "_":
            m = _WORD.match(text, i)
            word = m.group().lower()
            nxt = text[m.end():m.end() + 1]
            if word in ("e", "b", "x", "n", "u") and nxt in ("'", '"', "&"):
                # E'..' (backslash escapes), U&'..' (unicode escapes), B/X/N strings: all refused
                raise SQLValidationError("special_string", "That kind of text value is not allowed.")
            if not c.isascii():
                raise SQLValidationError("non_ascii_ident", "Quote names that contain special letters.")
            tokens.append(Token("word", word))
            i = m.end()
        elif c in "(),[]":
            tokens.append(Token("punct", c))
            i += 1
        elif c in _OPS:
            j = i
            while j < n and text[j] in _OPS and not text.startswith(("--", "/*"), j):
                j += 1
            tokens.append(Token("op", text[i:j]))
            i = j
        else:
            raise SQLValidationError("bad_char", "That query contains characters that are not allowed.")
        if len(tokens) > MAX_TOKENS:
            raise SQLValidationError("too_long", "That query is too long.")
    return tokens


def validate_select(query: str, allowed_tables: set[str] | None = None) -> str:
    """Returns the cleaned query, or raises SQLValidationError (a ValueError)."""
    text = (query or "").strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise SQLValidationError("empty", "The query is empty.")
    toks = tokenize(text)
    if not toks or toks[0].kind != "word" or toks[0].value not in ("select", "with"):
        raise SQLValidationError("not_select", "Only SELECT queries are allowed.")

    allowed = {t.lower() for t in allowed_tables} if allowed_tables is not None else None
    ctes = {
        toks[i].value.lower() for i in range(len(toks) - 2)
        if toks[i].kind in ("word", "qident") and toks[i + 1] == Token("word", "as")
        and (toks[i + 2].value == "(" or toks[i + 2] == Token("word", "materialized"))
    }

    depth, joins = 0, 0
    stack: list[str] = []          # what opened each "(": a function name or ""
    for i, t in enumerate(toks):
        prev = toks[i - 1] if i else None
        nxt = toks[i + 1] if i + 1 < len(toks) else None

        if t.kind == "word":
            w = t.value
            if w in FORBIDDEN_WORDS:
                raise SQLValidationError("forbidden_word", "That query uses something that is not allowed.")
            if w.startswith("pg_") or w == "information_schema":
                raise SQLValidationError("system_catalog", "System tables are not available.")
            if w == "for" and nxt and nxt.kind == "word" and nxt.value in ("update", "share", "no", "key"):
                raise SQLValidationError("locking", "Locking queries are not allowed.")
            if w == "join":
                joins += 1
            if nxt and nxt.value == "(" and nxt.kind == "punct":
                if w not in ALLOWED_FUNCTIONS and w not in _STRUCTURAL:
                    raise SQLValidationError("function", f"The function {w}() is not allowed.")
            if w in ("from", "join") and not (stack and stack[-1] in _FROM_INSIDE):
                _check_relation(nxt, allowed, ctes)

        elif t.kind == "qident":
            name = t.value.lower()
            if name.startswith("pg_") or name == "information_schema" or name.startswith(("dept_", "rd_")):
                raise SQLValidationError("system_catalog", "System tables are not available.")
            if nxt and nxt.kind == "punct" and nxt.value == "(" and not (prev and prev.value == "as"):
                raise SQLValidationError("function", "Quoted function names are not allowed.")
            if _DATASET_TABLE.match(name) and allowed is not None and name not in allowed:
                raise SQLValidationError("table_access", "That query uses a table you do not have access to.")

        elif t.kind == "punct" and t.value == "(":
            depth += 1
            if depth > MAX_DEPTH:
                raise SQLValidationError("too_deep", "That query is nested too deeply.")
            stack.append(prev.value if prev and prev.kind == "word" else "")
        elif t.kind == "punct" and t.value == ")":
            depth -= 1
            if depth < 0:
                raise SQLValidationError("syntax", "That query has unbalanced brackets.")
            stack.pop()

        if t.kind == "word" and _DATASET_TABLE.match(t.value) and allowed is not None and t.value not in allowed:
            raise SQLValidationError("table_access", "That query uses a table you do not have access to.")

    if depth != 0:
        raise SQLValidationError("syntax", "That query has unbalanced brackets.")
    if joins > MAX_JOINS:
        raise SQLValidationError("too_many_joins", "That query joins too many tables.")
    return text


def _check_relation(nxt: Token | None, allowed: set[str] | None, ctes: set[str]) -> None:
    """The name right after FROM / JOIN must be a subquery, a WITH name or one of the allowed spreadsheet tables."""
    if nxt is None:
        raise SQLValidationError("syntax", "That query is incomplete.")
    if nxt.kind == "punct" and nxt.value == "(":
        return
    if nxt.kind not in ("word", "qident"):
        raise SQLValidationError("relation", "That query reads from something that is not allowed.")
    name = nxt.value.lower() if nxt.kind == "word" else nxt.value
    if name in ctes:
        return
    if allowed is None:
        if _DATASET_TABLE.match(name):
            return
    elif name in allowed:
        return
    raise SQLValidationError("table_access", "That query uses a table you do not have access to.")


def referenced_tables(query: str) -> list[str]:
    """The spreadsheet tables a (validated) query mentions, for the audit log."""
    found = []
    for t in tokenize(query):
        if t.kind in ("word", "qident") and _DATASET_TABLE.match(t.value.lower()):
            if t.value.lower() not in found:
                found.append(t.value.lower())
    return found