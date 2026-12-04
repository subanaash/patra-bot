import csv
import io
import itertools
import re
import uuid
from datetime import date, datetime

from openpyxl import load_workbook
from psycopg import sql

from app.core.db import dept_reader, dept_schema, ensure_department_schema, get_conn
from app.repositories import datasets as repo

MAX_ROWS = 50000
MAX_COLS = 100
_NUMBER = re.compile(r"^[-+]?\d+(\.\d+)?$")
_THOUSANDS = re.compile(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _read_csv(data: bytes) -> list[list]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(itertools.islice(csv.reader(io.StringIO(text), dialect), MAX_ROWS + 1))


def _read_xlsx(data: bytes, base: str) -> list[tuple[str, list[list]]]:
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        out = []
        for ws in wb.worksheets:
            rows = [list(r) for r in itertools.islice(ws.iter_rows(values_only=True), MAX_ROWS + 1)]
            out.append((f"{base} - {ws.title}", rows))
        return out
    finally:
        wb.close()


def read_tables(data: bytes, ext: str, base: str) -> list[tuple[str, list[list]]]:
    if ext == ".csv":
        return [(base, _read_csv(data))]
    return _read_xlsx(data, base)


def _text(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, bool):
        return "true" if v else "false"
    s = str(v).strip()
    return s or None


def _number(s):
    if s is None:
        return None
    t = s.replace(",", "") if _THOUSANDS.match(s) else s
    if not _NUMBER.match(t):
        return None
    digits = t.lstrip("+-")
    if len(digits) > 1 and digits.startswith("0") and not digits.startswith("0."):
        return None  # keeps ids like 00123 as text
    return t


def _is_date(s) -> bool:
    if not _DATE.match(s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _infer(values: list) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return "text"
    if all(_number(v) is not None for v in present):
        return "numeric"
    if all(_is_date(v) for v in present):
        return "date"
    return "text"


def _column_names(headers: list[str]) -> list[str]:
    names, seen = [], set()
    for i, h in enumerate(headers, start=1):
        base = re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_") or f"col_{i}"
        if base[0].isdigit():
            base = "c_" + base
        name, n = base[:40], 2
        while name in seen:
            name = f"{base[:36]}_{n}"
            n += 1
        seen.add(name)
        names.append(name)
    return names


def load_tables(department_id: str, document_id: str, data: bytes, ext: str, base: str) -> list[dict]:
    created = []
    schema = dept_schema(department_id)
    role, _ = dept_reader(department_id)

    with get_conn() as conn:
        ensure_department_schema(conn, department_id)

        for title, raw in read_tables(data, ext, base):
            raw = [r for r in raw if any(c not in (None, "") for c in r)]
            if len(raw) < 2:
                continue

            headers = [_text(h) or "" for h in raw[0]][:MAX_COLS]
            names = _column_names(headers)
            width = len(names)
            body = [[_text(c) for c in (list(r) + [None] * width)[:width]] for r in raw[1:]]
            types = [_infer([r[i] for r in body]) for i in range(width)]
            converted = [[_number(v) if t == "numeric" else v for v, t in zip(r, types)] for r in body]
            table = "ds_" + uuid.uuid4().hex[:12]

            conn.execute(
                sql.SQL("CREATE TABLE {}.{} ({})").format(
                    sql.Identifier(schema),
                    sql.Identifier(table),
                    sql.SQL(", ").join(
                        sql.SQL("{} {}").format(sql.Identifier(n), sql.SQL(t)) for n, t in zip(names, types)
                    ),
                )
            )
            with conn.cursor() as cur:
                with cur.copy(
                    sql.SQL("COPY {}.{} ({}) FROM STDIN").format(
                        sql.Identifier(schema),
                        sql.Identifier(table),
                        sql.SQL(", ").join(sql.Identifier(n) for n in names),
                    )
                ) as copy:
                    for r in converted:
                        copy.write_row(r)
            conn.execute(
                sql.SQL("GRANT SELECT ON {}.{} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role)
                )
            )

            columns = [{"name": n, "type": t, "original": h or n} for n, t, h in zip(names, types, headers)]
            sample = [dict(zip(names, r)) for r in converted[:3]]
            repo.create(conn, department_id, document_id, schema, table, title, columns, len(converted), sample)
            created.append({"title": title, "rows": len(converted)})

    return created