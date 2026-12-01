# `backend/tests/unit/test_database_probe_and_bm25_lifecycle.py`

## Purpose
Offline unit tests verifying Phase 05 `Settings` validation/redaction, `postgres_database_probe` states (`NOT_CONFIGURED`, `READY`, `UNAVAILABLE`) without credential leakage, and thread-safe lazy BM25 reconstruction in `SnapshotAwareRetriever`.

## Coverage & Execution
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/unit/test_database_probe_and_bm25_lifecycle.py -v`.
- **Current status:** `PASSED` (verified in full pytest run: 99 passed).
