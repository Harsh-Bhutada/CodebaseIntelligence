# `backend/app/services/analysis_lifecycle.py`

## Purpose
Implements the single-process persistent `PostgresAnalysisService` (`AnalysisService` protocol) and idempotent `recover_on_startup` routine coordinating bounded background workers, staged snapshot ingestion, historical snapshot retention across reindex, atomic repository deletion, and startup recovery.

## Classes & Functions
- `ConflictError(AppError)`: HTTP `409` (`ErrorCode.CONFLICT`) raised when concurrent active repo/source jobs or shutdown state prevent a job submission.
- `StartupRecoveryReport`: frozen summary capturing `skipped_due_to_active_workers`, failed interrupted job/snapshot counts, cleaned derived snapshots, hydrated active snapshots, and sanitized cleanup errors.
- `recover_on_startup(storage, vector_index, keyword_index, *, snapshot_retriever=None, has_active_workers=None, warm_active_bm25=False)`:
  - Checks `has_active_workers()` first so recovery never interferes with active in-process workers.
  - Fails interrupted `QUEUED`/`RUNNING` jobs (`INTERRUPTED_ON_RESTART`), marks incomplete `STAGING` and interrupted `DELETING` snapshots `FAILED`, preserves all prior healthy `READY` snapshots and `active_snapshot_id`, and deletes orphaned staging derived Chroma/BM25 entries cleanly.
- `PostgresAnalysisService`:
  - Uses a bounded `ThreadPoolExecutor(max_workers=max_concurrent_jobs)` (default `1`) and lock-guarded queue counter bounded by `max_queued_jobs` (default `10`), rejecting overflow with `BudgetExceededError`.
  - Prevents concurrent `ingest`/`reindex`/`delete` operations on the same repository or source via `ConflictError`.
  - `submit`, `reindex`, `delete_repository`, `submit_report`, `wait_for_job`, `shutdown(wait=True)`, `has_active_workers()`, `retriever`.
- `submit_report(snapshot_id, summary_service)`: Validates `READY` snapshot & repository external LLM consent (`ProviderUnavailableError` 503), guards duplicate report snapshots (`_active_report_snapshots`) and conflicting active repo jobs (`ConflictError` 409), persists `JobKind.REPORT`/`JobStage.REPORTING` before scheduling on the bounded executor, runs `summary_service.generate(snapshot_id)`, and marks `SUCCEEDED` only after validated report persistence completes.
  - Reindex creates a brand-new `STAGING` snapshot while keeping prior `READY` snapshots intact in PostgreSQL and Chroma and evicting superseded BM25 state (`evict_superseded_bm25=True`) with lazy reconstruction via `SnapshotAwareRetriever`.
  - Deletion clears `active_snapshot_id`, transitions all snapshots to `DELETING`, deletes all historical snapshots from Chroma & BM25 idempotently, and commits `Job=SUCCEEDED` + `DELETE Repository` in one transaction (`complete_repository_deletion`).

## Assumptions, Limitations & Testing
- Assumes single-process deployment (no Redis/Celery cross-process lock).
- Retains historical `READY` snapshots indefinitely without automatic pruning until explicit repository deletion.
- Tested in `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`.

## Interview Questions & Answers
1. **Why transition snapshots to `DELETING` and clear `active_snapshot_id` before deleting Chroma/BM25 entries?**
   Because SQL deletion and Chroma deletion cannot share one atomic ACID commit; marking snapshots `DELETING` first ensures queries fail closed (`SnapshotNotReadyError`) even if derived cleanup is interrupted mid-way.
2. **Why default `max_concurrent_jobs=1`?**
   Embedding models (`sentence-transformers`) and AST parsing are CPU/memory intensive in a local single-user process; serializing heavy background jobs avoids thread contention while maintaining bounded queueing (`max_queued_jobs=10`).
