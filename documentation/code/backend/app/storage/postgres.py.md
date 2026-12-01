# `backend/app/storage/postgres.py`

## Purpose
Implements all 9 frozen storage protocols (`RepositoryStore`, `SnapshotStore`, `JobStore`, `FileStore`, `SymbolStore`, `GraphStore` + `GraphQuery`, `ChunkStore`, `SummaryStore`, `ReportStore`) plus `PostgresStorageBundle` atomic lifecycle transitions over PostgreSQL 16 via SQLAlchemy 2.

## Classes & Methods
- Row/domain mappers normalize PostgreSQL `DateTime(timezone=True)` timestamps to UTC and construct frozen Pydantic models cleanly.
- `PostgresRepositoryStore`: paginated listing, strict `set_active_snapshot` (checks repo match and `SnapshotStatus.READY`), safe `delete` clearing `active_snapshot_id`.
- `PostgresSnapshotStore`, `PostgresFileStore`, `PostgresSymbolStore` (joins `FileRow` to enforce `snapshot_id` isolation on symbol reads), `PostgresChunkStore` (joins `FileRow` to recover `path` and preserve input `chunk_ids` ordering), `PostgresSummaryStore` (upsert by `(snapshot_id, scope_kind, scope_id)`), `PostgresReportStore`.
- `PostgresGraphStore`: validates same-snapshot file references on `save_graph`, performs bounded depth/kind/limit BFS subgraph traversal on `load_graph`, and implements `GraphQuery` (`get_graph`, `get_neighbors`).
- `PostgresJobStore`: enforces `job.repo_id is not None` for new jobs, redacts/truncates `error_message` to 2000 chars in `update_progress`, provides `attach_snapshot`, `has_active_job`, `list_by_repo`, and bulk `mark_interrupted_failed()`.
- `PostgresStorageBundle`:
  - `prepare_repository_deletion(repo_id)`: atomically clears `active_snapshot_id` and transitions all repo snapshots to `SnapshotStatus.DELETING` so retrieval blocks immediately before derived-index deletion begins.
  - `complete_repository_deletion(repo_id, job_id)`: in **one transaction**, marks the `DELETE` job `SUCCEEDED` (`stage=DELETING`, `progress=1.0`) and executes `DELETE FROM repositories WHERE id = repo_id`, leveraging PostgreSQL `ON DELETE SET NULL` to keep the completed `Job` queryable with `repo_id=None, snapshot_id=None`.
  - `fail_incomplete_states_on_startup()`: atomically transitions interrupted `queued`/`running` jobs to `FAILED`, `staging` snapshots to `FAILED`, and interrupted `deleting` snapshots to `FAILED`.

## Complexity & Security
- Parameterized SQLAlchemy queries prevent SQL injection; `redact_secrets` strips secrets from persisted job failures.
- BFS graph loading runs in $O(|V| + |E|)$ memory per queried snapshot; very large graphs rely on the frozen `limit` bound (`default=200`).
- Tested in `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`.

## Interview Questions & Answers
1. **Why update `JobRow` to `SUCCEEDED` and delete `RepositoryRow` with SQL `update`/`delete` inside `complete_repository_deletion`?**
   Using explicit SQL statements before refreshing `JobRow` ensures PostgreSQL applies `ON DELETE SET NULL` cleanly without SQLAlchemy ORM relationship identity-map conflicts, making both repo removal and terminal job state atomic in one commit.
2. **How does `PostgresSymbolStore.get(snapshot_id, symbol_id)` enforce snapshot isolation when `symbols` has no `snapshot_id` column?**
   It joins `SymbolRow` to `FileRow` on `file_id` and filters `FileRow.snapshot_id == snapshot_id`, preventing cross-snapshot symbol leakage.
