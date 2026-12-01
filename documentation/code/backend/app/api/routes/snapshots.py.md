# `backend/app/api/routes/snapshots.py`

## Purpose
Thin synchronous FastAPI router exposing snapshot-scoped endpoints under `/api/v1/snapshots/{snapshot_id}`:
- `GET /files` & `GET /files/{file_id}` (`start_line`, `end_line` inclusive 1-based slicing)
- `GET /symbols` (with optional snapshot-verified `file_id`)
- `GET /graph` (supporting both `EdgeKind` and `GraphNodeKind` filtering, `node_id`, `depth`, `limit`)
- `POST /search` (delegating to `SnapshotAwareRetriever` for hybrid search + lazy BM25 reconstruction)
- `POST /chat` (delegating to `ToolCallingOrchestrator` with consent, budgets, and span validation)
- `GET /report` (latest persisted `Report`) & `POST /report` (`202` queued `JobKind.REPORT` job via `PostgresAnalysisService.submit_report`)

## Snapshot & Consent Safeguards
`_require_ready_snapshot` rejects non-existent, deleted, `staging`, `failed`, or `deleting` snapshots (`404`/`409`). File and symbol lookups reject cross-snapshot identifiers (`404`). Chat and report routes enforce external LLM consent via `ToolCallingOrchestrator` and `PostgresAnalysisService.submit_report`.
