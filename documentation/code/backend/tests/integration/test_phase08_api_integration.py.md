# `backend/tests/integration/test_phase08_api_integration.py`

## Purpose
Full Phase 08 FastAPI `TestClient` + PostgreSQL 16.16 (`codeintel_test`) integration test suite covering `AppContainer` composition, partial initialization cleanup, unconfigured/unreachable DB health & 503 guards, startup recovery, OpenAPI schema coverage of all 15 endpoints, repository/job lifecycle, snapshot browsing, search + lazy BM25 rebuild, tool-calling chat + insufficient-evidence/consent guards, async report generation + prior `READY` report preservation, queue/conflict bounds, and detached `delete` job (`repo_id=None`).

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/integration/test_phase08_api_integration.py -v`
- **Current status:** `PASSED` (3 tests passed against PostgreSQL 16.16 `codeintel_test` as part of 116 passed backend tests on `2026-12-02`).
