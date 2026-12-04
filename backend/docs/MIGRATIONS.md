# Database migrations

Patra Bot keeps its PostgreSQL schema in numbered SQL files, applied by a small runner (`app/core/migrate.py`).
Every change to the database goes through a migration. Nobody edits tables by hand, and `init_db()` is the only
thing that creates the schema.

## What exists

| # | Upgrade file | What it adds | Downgrade |
|---|---|---|---|
| 0000 | `0000_baseline.sql` | The original single-organization schema: departments, users, documents, chunks (pgvector), conversations, activity, reports, datasets, structured records, agent runs, tool calls, comparisons, generated/uploaded images. All `IF NOT EXISTS`, so on a live database it changes nothing. | Refuses on purpose (it would delete everything). Restore from a backup. |
| 0001 | `0001_tenancy_tables.sql` | `organizations`, `organization_members` (org roles), new `workspaces` (+ old one kept as `workspaces_legacy`), `workspace_members` (workspace roles), `invitations`, `workspace_settings`, `workspace_agents`, `workspace_memory`, `audit_logs`, `migration_quarantine`; nullable `organization_id` / `workspace_uid` on the old tables. | Drops those tables/columns, but only if they hold no rows. |
| 0002 | `0002_backfill_legacy.sql` | Moves existing data into the model without guessing: one default organization, each old workspace becomes a private workspace owned by its creator, anything undecidable is quarantined for an admin. | Clears the stamps and the generated organization/workspaces. Refuses if newer data exists. |
| 0003 | `0003_enforce_isolation.sql` | Makes isolation a database rule: workspace and organization become mandatory, composite foreign keys keep a row's organization equal to its workspace's, chunks/comparisons must share their document's workspace, chats and activity are keyed by workspace. | Restores the text ids and old keys from `workspaces`; no rows deleted. |
| 0004 | `0004_workspace_management.sql` | Workspace `visibility` (private by default), exactly one owner per workspace, `expired` invitations, `responded_by`, look-up indexes. | Drops those additions; `expired` becomes `revoked`. |

Applied files are recorded in `schema_migrations (name, applied_at)`. That table already exists in your
database, so **nothing needs to be stamped or converted**: the new runner reads it as is.

## Why not Alembic

Alembic is built around SQLAlchemy models and autogenerate. Patra Bot has no SQLAlchemy models: it uses
`psycopg` with hand-written SQL, and its migrations are SQL with data backfills (`DO $$ ... $$` blocks, pgvector,
schema-per-department). Alembic would add a dependency and an `alembic_version` table, and would require the live
database to be "stamped", with no benefit for this code base. The existing runner already gave transactions,
ordering and a lock. It lacked downgrades and safety checks, and those are now added. If the project later adopts
SQLAlchemy models, the SQL files can be wrapped as Alembic revisions (`op.execute(...)`), but that is a separate decision.

## Development

```bash
cd backend
python -m app.core.migrate --verify     # checks the files, no database needed
python -m app.core.migrate --status     # applied / PENDING
python -m app.core.migrate              # apply everything pending
```

With `AUTO_MIGRATE=true` (the default) the server also applies pending migrations when it starts, so
`uvicorn app.main:app` is enough on your machine. In Docker, run the commands inside the backend container:
`docker exec -it <backend-container> python -m app.core.migrate --status`.

Rolling back in development:

```bash
python -m app.core.migrate --down                  # shows what one step would undo
python -m app.core.migrate --down --yes            # undo the newest migration
python -m app.core.migrate --down --to 2 --yes     # undo everything newer than 0002
```

Tests: `pytest tests/test_migrations.py`. For the full upgrade/rollback test on real PostgreSQL, create an empty
database whose name ends in `_test` (it must be able to `CREATE EXTENSION vector`) and set `TEST_DATABASE_URL`.
The tests wipe that database's `public` schema, so they refuse any other name.

## Production

1. **Back up first**: `pg_dump -Fc "$DATABASE_URL" -f patra-$(date +%F).dump`
2. Set `AUTO_MIGRATE=false` in the server's environment. The server then never changes the schema itself;
   it refuses to start if migrations are pending, which catches a forgotten migration step.
3. As part of each release, before starting the new version:
   ```bash
   python -m app.core.migrate --verify
   python -m app.core.migrate --status
   python -m app.core.migrate
   ```
   Run it once, not once per server. A database lock makes concurrent runs safe, the second simply finds nothing to do.
4. Start the new application version.

Each migration file runs in one transaction. If it fails, PostgreSQL undoes that file completely and the error is
printed; fix the cause and run again. A long-running migration holds locks on the tables it changes, so run
0003-style changes at a quiet time.

First deployment of this version on an existing database: the only new thing is the runner and the `.down.sql` files.
`schema_migrations` already lists 0000-0004, so `--status` should show all five as applied and `migrate` does nothing.

### Rolling back in production

Prefer **rolling forward** (a new migration that fixes the problem). Use `--down` only for a release you just
made, with a backup taken, and **roll the application code back first or at the same time**: the old code does
not work against the new schema and vice versa.

| Rollback of | Loses | Refuses when |
|---|---|---|
| 0004 | `workspaces.visibility`, `invitations.responded_by`; `expired` becomes `revoked` | never |
| 0003 | nothing (text ids rebuilt) | two departments share a name across organizations, or two chats in one department share an id |
| 0002 | generated organization, workspaces, owner memberships, quarantine list | a second organization, a workspace made after migration, shared members, workspace memory/agents/settings or invitations exist |
| 0001 | nothing (it refuses instead) | any of its tables still has rows |
| 0000 | always refuses | always |

The refusals are deliberate: a downgrade will not silently delete organizations, memberships, invitations,
audit history or workspace memory. When it refuses, nothing has changed.

## Adding a migration

1. Take the next number: `0005_short_name.sql`. Lowercase letters, digits and underscores only.
2. Write the matching `0005_short_name.down.sql`. If the change cannot be undone safely, make the down file
   `RAISE EXCEPTION` with an explanation, as 0000 does, rather than leave it out.
3. Never edit a file that has been applied anywhere. Add a new one.
4. Make the change safe for existing data: add columns as nullable (or with a default), backfill, and only then
   add `NOT NULL` or constraints, as 0001, 0002 and 0003 do.
5. `python -m app.core.migrate --verify`, then apply it to a copy of production data before releasing.

The runner refuses to apply a pending migration that is numbered below one already applied (out of order).

## Not managed by migrations

* **Per-department data schemas and read-only roles** (`dept_<id>`, `rd_<id>`), and the tables created in them for
  uploaded CSV/XLSX files, are created at run time by `ensure_department_schema` and the dataset service. Migrations
  never touch them, and a downgrade leaves them in place.
* `app/sql/archive/schema.old.sql` is history only. It is never executed.