# `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`

## Purpose
Real PostgreSQL 16.16 integration test suite exercising Alembic migrations (`upgrade head` / `downgrade base` / `upgrade head`), strict `TEST_DATABASE_URL` isolation safeguards, all 9 PostgreSQL storage adapters, transaction rollback, snapshot isolation, `PostgresAnalysisService` job bounds/conflicts, reindex retention + historical BM25 rebuild, `recover_on_startup`, and atomic deletion preserving completed `DELETE` jobs (`repo_id=None`).

## Safety Guards & Execution
- Requires `TEST_DATABASE_URL` (`codeintel_test_app` -> `codeintel_test`); never falls back to `DATABASE_URL` and fails immediately on `postgres`, `codeintel_app`, or non-`*_test` DB targets.
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/integration/test_postgres_persistence_and_lifecycle.py -v`.
- **Current status:** `PASSED` (verified against `codeintel_test`: 99 passed in full pytest run).
