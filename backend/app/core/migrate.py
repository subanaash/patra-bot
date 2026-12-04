"""Migration runner for Patra Bot (plain SQL, PostgreSQL).

Files live in app/sql/migrations/:
    NNNN_name.sql        upgrade   (applied once, in number order)
    NNNN_name.down.sql   downgrade (undoes exactly that upgrade)

Every file runs inside ONE transaction, so a failed migration changes nothing.
A database-wide lock stops two servers from migrating at the same moment.
Applied files are recorded in the schema_migrations table (name, applied_at).

Commands (run from the backend folder):
    python -m app.core.migrate                    apply everything pending
    python -m app.core.migrate --upto 3           apply pending files up to number 0003
    python -m app.core.migrate --status           list applied / pending
    python -m app.core.migrate --verify           check the files themselves (no database needed)
    python -m app.core.migrate --down             show what a one-step rollback would do
    python -m app.core.migrate --down --yes       roll back the newest migration
    python -m app.core.migrate --down --steps 2 --yes
    python -m app.core.migrate --down --to 2 --yes   roll back until 0002 is the newest applied
"""
import argparse
import logging
import re
import sys
from pathlib import Path

from app.core.config import settings

logger = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).resolve().parents[1] / "sql" / "migrations"
LOCK_ID = 7_243_001  # any fixed number: "Patra Bot migrations"

_UP = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
_DOWN = re.compile(r"^(\d{4})_[a-z0-9_]+\.down\.sql$")


def _files() -> list[Path]:
    """Upgrade files only (the .down.sql files never match), sorted by number."""
    return sorted(p for p in MIGRATIONS.iterdir() if _UP.match(p.name))


def _number(name: str) -> int:
    return int(name[:4])


def _down_file(name: str) -> Path:
    return MIGRATIONS / (name[: -len(".sql")] + ".down.sql")

def _connect(url: str | None):
    import psycopg  # imported here so --verify works even if the database driver cannot load

    return psycopg.connect(url or settings.database_url)


def _prepare(conn) -> set[str]:
    """Takes the lock, makes sure the tracking table exists, returns the applied names."""
    conn.execute("SELECT pg_advisory_lock(%s)", [LOCK_ID])
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    conn.commit()
    return {r[0] for r in conn.execute("SELECT name FROM schema_migrations").fetchall()}


def _unlock(conn) -> None:
    conn.rollback()
    conn.execute("SELECT pg_advisory_unlock(%s)", [LOCK_ID])
    conn.commit()


def migrate(url: str | None = None, upto: int | None = None) -> list[str]:
    """Applies pending migrations (optionally only up to number `upto`). Returns the names applied."""
    applied_now: list[str] = []
    with _connect(url) as conn:
        try:
            done = _prepare(conn)
            files = _files()
            known = {p.name for p in files}

            unknown = sorted(done - known)
            if unknown:
                # Normal when an older version of the code runs against a newer database.
                logger.warning("Database has migrations this code does not know: %s", ", ".join(unknown))

            pending = [p for p in files if p.name not in done]
            newest_done = max((_number(n) for n in done & known), default=-1)
            late = [p.name for p in pending if _number(p.name) < newest_done]
            if late:
                raise RuntimeError(
                    "Migrations would run out of order: " + ", ".join(late)
                    + " is older than one that was already applied. Fix the numbering or apply it by hand."
                )

            for path in pending:
                if upto is not None and _number(path.name) > upto:
                    break
                logger.info("Applying migration %s", path.name)
                try:
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", [path.name])
                    conn.commit()
                except Exception:
                    conn.rollback()
                    logger.exception("Migration %s failed and was rolled back", path.name)
                    raise
                applied_now.append(path.name)
        finally:
            _unlock(conn)
    return applied_now


def _pick_down(applied: list[str], steps: int = 1, to: int | None = None) -> list[str]:
    """Which applied migrations a rollback would undo, newest first."""
    newest_first = sorted(applied, reverse=True)
    if to is not None:
        return [n for n in newest_first if _number(n) > to]
    return newest_first[:steps]


def downgrade(url: str | None = None, steps: int = 1, to: int | None = None) -> list[str]:
    """Rolls back the newest `steps` migrations, or everything newer than number `to`.
    Each rollback is its own transaction. Returns the names rolled back."""
    if to is None and steps < 1:
        raise ValueError("steps must be at least 1")
    undone: list[str] = []
    with _connect(url) as conn:
        try:
            done = _prepare(conn)
            known = {p.name for p in _files()}
            targets = _pick_down([n for n in done if n in known], steps, to)
            missing = [n for n in targets if not _down_file(n).exists()]
            if missing:  # check everything before touching anything
                raise FileNotFoundError("No downgrade file for: " + ", ".join(missing))
            for name in targets:
                logger.info("Rolling back %s", name)
                try:
                    conn.execute(_down_file(name).read_text(encoding="utf-8"))
                    conn.execute("DELETE FROM schema_migrations WHERE name = %s", [name])
                    conn.commit()
                except Exception:
                    conn.rollback()
                    logger.exception("Rollback of %s failed and was undone; the database is unchanged by it", name)
                    raise
                undone.append(name)
        finally:
            _unlock(conn)
    return undone


def status(url: str | None = None) -> list[tuple[str, bool]]:
    with _connect(url) as conn:
        try:
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations").fetchall()}
        except Exception as error:
            if getattr(error, "sqlstate", None) != "42P01":  # 42P01 = the table does not exist yet
                raise
            done = set()
    return [(p.name, p.name in done) for p in _files()]


def pending(url: str | None = None) -> list[str]:
    return [name for name, ok in status(url) if not ok]


def verify() -> list[str]:
    """Checks the migration files only (no database). Returns a list of problems; empty = fine."""
    problems: list[str] = []
    ups = _files()
    numbers = [_number(p.name) for p in ups]
    if numbers != list(range(len(numbers))):
        problems.append(f"Numbers must run 0000, 0001, 0002 ... with no gaps or repeats (found {numbers}).")
    for p in ups:
        if not _down_file(p.name).exists():
            problems.append(f"{p.name}: no matching {_down_file(p.name).name}")
    for p in MIGRATIONS.iterdir():
        if p.suffix != ".sql":
            continue
        if _UP.match(p.name):
            continue
        if _DOWN.match(p.name):
            up = p.name[: -len(".down.sql")] + ".sql"
            if not (MIGRATIONS / up).exists():
                problems.append(f"{p.name}: there is no upgrade file {up}")
        else:
            problems.append(f"{p.name}: ignored, the name must look like 0005_short_name.sql")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.core.migrate", description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="list applied and pending migrations")
    mode.add_argument("--verify", action="store_true", help="check the migration files (no database needed)")
    mode.add_argument("--down", action="store_true", help="roll back (prints a plan unless --yes is given)")
    parser.add_argument("--upto", type=int, help="upgrade only up to this number")
    parser.add_argument("--steps", type=int, default=1, help="with --down: how many migrations to undo (default 1)")
    parser.add_argument("--to", type=int, help="with --down: undo everything newer than this number")
    parser.add_argument("--yes", action="store_true", help="with --down: really do it")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.verify:
        problems = verify()
        for p in problems:
            print("PROBLEM  " + p)
        print("Migration files are consistent." if not problems else f"{len(problems)} problem(s) found.")
        return 1 if problems else 0

    if args.status:
        for name, ok in status():
            print(("applied  " if ok else "PENDING  ") + name)
        return 0

    if args.down:
        applied = [n for n, ok in status() if ok]
        targets = _pick_down(applied, args.steps, args.to)
        if not targets:
            print("Nothing to roll back.")
            return 0
        if not args.yes:
            print("Would roll back (newest first):")
            for n in targets:
                print("  " + n)
            print("Back up the database first, then run again with --yes.")
            return 1
        done = downgrade(steps=args.steps, to=args.to)
        print("Rolled back: " + ", ".join(done))
        return 0

    names = migrate(upto=args.upto)
    print("Applied: " + (", ".join(names) if names else "nothing (already up to date)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())