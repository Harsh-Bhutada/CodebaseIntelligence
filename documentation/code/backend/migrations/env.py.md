# `backend/migrations/env.py`

## Purpose
Configures Alembic offline and online migration execution targeting `app.storage.schema.Base.metadata`.

## Functions & Safety Rules
- `_resolve_migration_url() -> str`:
  1. Checks `-x db_url=...` when explicitly passed.
  2. Checks `-x db_env=test` -> reads **only** `TEST_DATABASE_URL` / `Settings.test_database_url` (never falls back to `DATABASE_URL`).
  3. Checks `ALEMBIC_DATABASE_URL`, then `DATABASE_URL` / `Settings.database_url`.
- `run_migrations_offline()` & `run_migrations_online()`: use `NullPool` ephemeral connections without passing URL strings through ConfigParser interpolation.
