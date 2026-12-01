# `backend/app/services/snapshot_retriever.py`

## Purpose
Provides `SnapshotAwareRetriever`, a service-layer wrapper around the Phase 03 `HybridRetriever` implementing the frozen `Retriever` protocol with snapshot eligibility enforcement (`SnapshotStatus.READY`) and deterministic thread-safe lazy BM25 reconstruction from authoritative PostgreSQL `ChunkStore`.

## Class & Logic
- `SnapshotAwareRetriever(retriever, keyword_index, snapshots, chunks)`:
  - `ensure_bm25_ready(snapshot_id) -> bool`: verifies `snapshot` exists (`NotFoundError`) and is `SnapshotStatus.READY` (`SnapshotNotReadyError`), inspects cache state + `_snapshots` map on `keyword_index`, and acquires a per-`snapshot_id` `threading.Lock` on cache miss to load chunks from `ChunkStore` and rebuild BM25 deterministically **once** across concurrent callers.
  - `evict(snapshot_id)`: deletes in-memory BM25 state via `keyword_index.delete_snapshot` under the per-snapshot lock without altering PostgreSQL or Chroma.
  - `mark_hydrated(snapshot_id)`: records active snapshots already indexed during ingestion.
  - `search(snapshot_id, query, limit, filters=None)`: guarantees BM25 availability before delegating to `HybridRetriever.search` so hybrid search never degrades silently to vector-only retrieval.

## Complexity, Limitations & Testing
- Lazy rebuild complexity is $O(C \log C + T)$ where $C$ is snapshot chunks and $T$ total chunk tokens; zero extra DB overhead on warm cache hits.
- Historical `READY` snapshots stay queryable indefinitely once rebuilt, consuming in-process RAM until explicitly evicted or repository-deleted.
- Tested in `backend/tests/unit/test_database_probe_and_bm25_lifecycle.py` and `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`.

## Interview Questions & Answers
1. **Why use a per-`snapshot_id` lock instead of one global lock for BM25 reconstruction?**
   A per-snapshot lock prevents duplicate `ChunkStore` scans when multiple threads query the same cold snapshot while allowing queries against already-warm snapshots to proceed without contention.
2. **What happens if `ChunkStore.list_by_snapshot` fails during lazy reconstruction?**
   The exception propagates cleanly rather than falling back silently to vector-only search, preserving retrieval contract guarantees.
