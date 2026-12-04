"""Scheduling rules: validation, time-zone maths and recurrence. Pure functions, no database."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings

RECURRENCES = ("none", "daily", "weekdays", "weekly", "monthly")
MAX_TITLE = 120
MAX_INSTRUCTION = 4000


class ScheduleError(ValueError):
    """A problem the user can fix (shown to them as is)."""


def get_zone(name: str | None) -> ZoneInfo:
    name = (name or settings.default_timezone).strip()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ScheduleError(f"Unknown time zone '{name}'. Use a name like Asia/Kathmandu or Europe/London.")


def parse_local(value: str, tz: ZoneInfo) -> datetime:
    """'2026-12-01 09:00' or '2026-12-01T09:00' (wall-clock time in `tz`) -> aware datetime in UTC.
    A value that already carries an offset (…Z, …+05:45) is honoured as written."""
    text = str(value or "").strip().replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ScheduleError("Dates must look like 2026-12-01 09:00 (year-month-day hour:minute, 24-hour clock).")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def parse_naive(value: str) -> datetime:
    """Wall-clock date and time without any zone (used for calendar events, which carry their own zone name)."""
    text = str(value or "").strip().replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ScheduleError("Dates must look like 2026-12-01 09:00 (year-month-day hour:minute, 24-hour clock).")
    return dt.replace(tzinfo=None)


def check_recurrence(value: str | None) -> str:
    rec = (value or "none").strip().lower()
    if rec not in RECURRENCES:
        raise ScheduleError("Repeat must be one of: " + ", ".join(RECURRENCES) + ".")
    return rec


def next_occurrence(anchor_utc: datetime, recurrence: str, tzname: str, after_utc: datetime) -> datetime | None:
    """The first run strictly after `after_utc` (UTC), keeping the same wall-clock time in the task's zone
    (so a 09:00 task stays at 09:00 across daylight-saving changes). None when nothing more will run."""
    if recurrence == "none":
        return anchor_utc if anchor_utc > after_utc else None

    tz = get_zone(tzname)
    a = anchor_utc.astimezone(tz).replace(tzinfo=None)
    now = after_utc.astimezone(tz).replace(tzinfo=None)

    if recurrence in ("daily", "weekdays", "weekly"):
        step = 7 if recurrence == "weekly" else 1
        delta = now - a
        n = 0 if delta < timedelta(0) else delta.days // step + 1
        cand = a + timedelta(days=n * step)
        while cand <= now:          # (only possible by a few hours around the boundary)
            cand += timedelta(days=step)
        if recurrence == "weekdays":
            while cand.weekday() >= 5:
                cand += timedelta(days=1)
    elif recurrence == "monthly":
        k = max(0, (now.year - a.year) * 12 + now.month - a.month - 1)
        while True:
            y, m = divmod(a.year * 12 + a.month - 1 + k, 12)
            m += 1
            cand = datetime(y, m, min(a.day, monthrange(y, m)[1]), a.hour, a.minute)
            if cand > now:
                break
            k += 1
    else:
        raise ScheduleError("Unknown repeat setting.")

    return cand.replace(tzinfo=tz).astimezone(timezone.utc)


def validate_new_task(title: str, instruction: str, run_at: str, tzname: str | None, recurrence: str | None):
    """Returns (title, instruction, anchor_utc, tzname, recurrence) or raises ScheduleError."""
    title = (title or "").strip()
    instruction = (instruction or "").strip()
    if not title:
        raise ScheduleError("A task needs a title.")
    if not instruction:
        raise ScheduleError("A task needs an instruction (what the agent should do).")
    if len(title) > MAX_TITLE:
        raise ScheduleError(f"The title is too long (max {MAX_TITLE} characters).")
    if len(instruction) > MAX_INSTRUCTION:
        raise ScheduleError(f"The instruction is too long (max {MAX_INSTRUCTION} characters).")
    tz = get_zone(tzname)
    rec = check_recurrence(recurrence)
    anchor = parse_local(run_at, tz)
    if anchor <= datetime.now(timezone.utc) + timedelta(seconds=30):
        raise ScheduleError("The first run must be in the future.")
    return title, instruction, anchor, tz.key, rec


def describe(recurrence: str, anchor_utc: datetime, tzname: str) -> str:
    local = anchor_utc.astimezone(get_zone(tzname))
    clock = f"{local:%H:%M}"
    return {
        "none": f"once, on {local:%A %Y-%m-%d} at {clock}",
        "daily": f"every day at {clock}",
        "weekdays": f"every weekday (Mon-Fri) at {clock}",
        "weekly": f"every {local:%A} at {clock}",
        "monthly": f"on day {local.day} of every month at {clock}",
    }[recurrence] + f" ({tzname})"


def local_text(value: datetime | None, tzname: str) -> str:
    return value.astimezone(get_zone(tzname)).strftime("%A %Y-%m-%d %H:%M") if value else "-"