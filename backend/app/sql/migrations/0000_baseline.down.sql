-- 0000 is the starting point Patra Bot already had in production. Undoing it would drop every table.
-- This file exists so the rollback chain is complete, and it refuses on purpose.
DO $$
BEGIN
  RAISE EXCEPTION 'Migration 0000 (baseline) cannot be downgraded: it would delete every table. Restore from a backup instead.';
END $$;