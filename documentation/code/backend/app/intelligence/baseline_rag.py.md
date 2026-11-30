# `backend/app/intelligence/baseline_rag.py`

## Purpose
Implements the frozen `Orchestrator` protocol (`BaselineRAGOrchestrator`) with snapshot readiness verification, repository consent gating, untrusted-data framing, citation verification, and abstention.

## Phase 04 Update
- Added optional `retriever: Retriever | None = None` to `__init__` (preserving full keyword-argument compatibility with Phase 01 callers).
- When `retriever` is supplied, `answer()` invokes `self._retriever.search(snapshot_id, clean_question, self._top_k)` directly without catching/falling back to vector-only retrieval on failure.
- When `retriever` is `None`, preserves the original `embedder` + `vector_index.search` path.

## Testing
- Tested for both paths and error propagation in `backend/tests/unit/test_memory_stores_and_rag_paths.py` and `backend/tests/unit/test_baseline_rag.py`.
