import hashlib
import hmac
from contextlib import contextmanager
from urllib.parse import urlsplit, urlunsplit

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import settings


pool = ConnectionPool(
    settings.database_url,
    min_size=1,
    max_size=10,
    kwargs={"row_factory": dict_row},
    configure=register_vector,
    open=False,
)


def init_db() -> None:
    from app.core.migrate import migrate, pending

    if settings.auto_migrate:
        migrate()
        return
    waiting = pending()
    if waiting:
        raise RuntimeError(
            "Database is not up to date (pending: " + ", ".join(waiting) + "). "
            "Run `python -m app.core.migrate` first, or set AUTO_MIGRATE=true."
        )


@contextmanager
def get_conn():
    # one block = one transaction: everything inside is saved together or not at all
    with pool.connection() as conn:
        yield conn


def dept_schema(dept_id: str) -> str:
    return "dept_" + str(dept_id).replace("-", "")


def dept_reader(dept_id: str) -> tuple[str, str]:
    name = "rd_" + str(dept_id).replace("-", "")
    password = hmac.new(settings.reader_secret.encode(), name.encode(), hashlib.sha256).hexdigest()
    return name, password


def ensure_department_schema(conn, dept_id: str) -> None:
    """Each department gets its own schema and its own read-only database user."""
    schema = dept_schema(dept_id)
    role, password = dept_reader(dept_id)
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role]).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(
        sql.SQL(verb + " ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
            sql.Identifier(role), sql.Literal(password)
        )
    )
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role)))
    # Defence in depth: these limits live on the ROLE, so they hold even if a connection forgets its options.
    conn.execute(sql.SQL("ALTER ROLE {} CONNECTION LIMIT 5").format(sql.Identifier(role)))
    conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(role)))
    conn.execute(
        sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
            sql.Identifier(role), sql.Literal(f"{settings.sql_statement_timeout_ms}ms")
        )
    )
    conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM {}").format(sql.Identifier(schema), sql.Identifier(role)))


def reader_conn(dept_id: str):
    """A separate connection as the department's read-only user. It cannot see any other department.

    Hardening: read-only session AND read-only transaction, a statement timeout, a lock timeout, a short
    idle-in-transaction timeout and a connect timeout. The role itself also has a connection limit (see above).
    """
    role, password = dept_reader(dept_id)
    parts = urlsplit(settings.database_url)
    host = parts.netloc.rsplit("@", 1)[-1]
    url = urlunsplit(parts._replace(netloc=f"{role}:{password}@{host}"))
    options = " ".join([
        "-c default_transaction_read_only=on",
        f"-c statement_timeout={int(settings.sql_statement_timeout_ms)}",
        "-c lock_timeout=1000",
        "-c idle_in_transaction_session_timeout=10000",
        f"-c search_path={dept_schema(dept_id)}",
    ])
    conn = psycopg.connect(url, options=options, connect_timeout=5)
    conn.read_only = True
    return conn