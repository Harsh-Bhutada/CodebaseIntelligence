# `backend/migrations/versions/0001_initial_schema.py`

## Purpose
Creates and cleanly rolls back all 12 initial authoritative PostgreSQL tables matching `app/storage/schema.py` and `DATABASE_SCHEMA.md`.

## Migration Structure
- `upgrade()`: creates `repositories` -> `snapshots` (+ `ix_snapshots_repo_id_status`) -> deferred FK `fk_repositories_active_snapshot_id` (`ON DELETE SET NULL`) -> `jobs` (with nullable `repo_id` `ON DELETE SET NULL` and nullable `snapshot_id` `ON DELETE SET NULL`) -> `files` -> `symbols` -> `imports` -> `graph_nodes` -> `graph_edges` -> `unresolved_references` -> `chunks` -> `summaries` (`JSONB` on PostgreSQL) -> `reports`, plus all check constraints, unique constraints, and indexes.
- `downgrade()`: drops indexes/tables in reverse foreign-key order and removes `fk_repositories_active_snapshot_id` before dropping `snapshots` and `repositories`.
- Tested via empty-DB `upgrade -> downgrade -> upgrade` cycle in `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`.
