# `backend/alembic.ini`

## Purpose
Configures Alembic's script location (`migrations`) and logging formatting for PostgreSQL schema migrations without storing any database URLs or credentials.

## Crucial Configuration
- `script_location = migrations`
- `prepend_sys_path = .`
- No `sqlalchemy.url` hardcoded; `migrations/env.py` resolves URLs at runtime from `-x db_url`, `-x db_env=test` (`TEST_DATABASE_URL`), `ALEMBIC_DATABASE_URL`, or `DATABASE_URL`.
