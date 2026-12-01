# `backend/tests/unit/test_github_ingestion.py`

## Purpose
Offline unit tests verifying `GitHubRepositoryReader` security boundaries, immutable commit SHA resolution, redirect allowlisting, streaming byte bounds, ZIP bomb/traversal/symlink rejection, error mapping, and shared filter parity with `LocalRepositoryReader`.

## Coverage & Execution
- Uses `httpx.MockTransport` and in-memory synthetic ZIP payloads (no live GitHub network calls).
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/unit/test_github_ingestion.py -v`.
- **Current status:** `PASSED` (verified in full pytest run: 99 passed).
