# `backend/app/services/analysis_engine.py`

## Purpose
Composes the integrated modular-monolith analysis engine (`IntegratedAnalysisEngine`) connecting local ingestion, Python AST parsing, symbol-aware chunking (`BaselineLineChunker` fallback), static graph building + NetworkX queries, BM25 + Chroma indexing, hybrid RRF retrieval, and citation-verified RAG over frozen protocols.

## Classes & Flow
- `AnalysisResult`: Frozen dataclass returning `repository`, `snapshot`, `files`, `symbols`, `imports`, `chunks`, `graph`, and `diagnostics`.
- `AnalysisFailureRecord`: Captures `snapshot_id`, `repo_id`, failed `stage`, redacted error details, and independent compensating-cleanup status (`cleanup_attempted`, `cleanup_succeeded`, `cleanup_errors`).
- `IntegratedAnalysisEngine`:
  - `ingest_local(...)` & `reindex(repo_id)` & `analyze_candidates_for_snapshot(repo, snapshot, candidates, *, on_stage=None)`: Create or execute a unique `STAGING` snapshot -> parse -> chunk -> sub-split any token-dense chunks within `embedder.max_input_tokens` via `_split_oversized_token_chunks(...)` -> build graph -> save files/symbols/chunks/graph -> index BM25 -> embed & upsert Chroma -> mark `READY` -> switch `active_snapshot_id`, emitting optional stage/progress callbacks for background `PostgresAnalysisService` tracking.
  - `_handle_pipeline_failure(...)`: Marks snapshot `FAILED`, attempts idempotent compensating cleanup on Chroma and BM25 independently, records cleanup errors separately without masking the original exception, and preserves any prior `READY` `active_snapshot_id`.
  - `search`, `get_graph`, `get_neighbors`, `ask`: Enforce `SnapshotStatus.READY` via `_require_ready_snapshot`.

## Complexity & Trade-offs
- **Pipeline time**: $O(F \cdot \text{AST} + C \log C + C \cdot d_{\text{embed}})$ per snapshot.
- **Compensating cleanup vs distributed transactions**: Because memory stores, Chroma, and BM25 do not share a single ACID transaction, failures use explicit compensating deletes per `snapshot_id` rather than pretending distributed atomicity.
- **Historical retention**: Successful `reindex()` retains prior `READY` snapshots isolated by `snapshot_id`, which increases RAM and Chroma storage until Phase 05 retention/deletion jobs are introduced.

## Interview Questions & Answers
1. **Why switch `active_snapshot_id` only after both BM25 and Chroma succeed?**
   Switching early would expose a partially indexed snapshot to user queries or break fallback to the last known good `READY` snapshot if embedding or vector upsert fails.
2. **What happens if compensating cleanup itself raises an error during a failed reindex?**
   The original exception is preserved and re-raised, `cleanup_succeeded=False` and `cleanup_errors` are recorded separately in `AnalysisFailureRecord`, the failed snapshot stays `FAILED` (`SnapshotNotReadyError` on query), and the prior `READY` `active_snapshot_id` remains untouched.
