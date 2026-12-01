# `backend/tests/integration/test_phase09_fullstack_wiring.py`

## Purpose
Verifies Phase 09 HTTP wire-contract compatibility between FastAPI endpoints (including CORS headers and `OPTIONS` preflight for `http://127.0.0.1:5173`, DTO keys expected by `frontend/src/types/contracts.ts`, bounded chat history validation, cross-snapshot isolation, and surviving repos after detached deletion `repo_id=null`) against PostgreSQL 16.16 `codeintel_test`.

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/integration/test_phase09_fullstack_wiring.py -v`
- **Current status:** `PASSED` (passed against PostgreSQL 16.16 `codeintel_test` as part of full `.venv\Scripts\python.exe -m pytest tests -v` on `2026-12-02`).
