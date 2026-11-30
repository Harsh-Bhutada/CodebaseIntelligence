# Phase 00 — Foundation and Contract Freeze

**Status:** `VERIFIED`  
**Baseline:** Local Git repository initialized at `C:/Users/nitin/Projects/CodebaseIntelligence` (ready for Phase 00 baseline commit).

## 1. Summary of Changes & Approved Decisions
- **Git & Environment Setup**:
  - Initialized isolated Git repository in `CodebaseIntelligence/` without altering parent `C:\Users\nitin\.git` or adding remotes (`git rev-parse --show-toplevel` confirmed `C:/Users/nitin/Projects/CodebaseIntelligence`).
  - Installed Python `3.12.16` via `uv` (`requires-python = ">=3.12,<3.13"`), created `backend/.venv`, and locked Phase 00 dependencies in `backend/uv.lock`. Global Python `3.13.1` left untouched.
  - Installed frontend dependencies in `frontend/node_modules` and `frontend/package-lock.json`.
  - Created `.gitignore` and optional `compose.yaml` (PostgreSQL 16 bound to `127.0.0.1:5432`, unused in Phase 00).
- **Frozen Contracts & Core Foundation**:
  - `backend/app/core/config.py`: `Settings` (`BAAI/bge-small-en-v1.5`, dim `384`, CPU, normalized; `openai/gpt-oss-120b`, `ALLOW_EXTERNAL_LLM=false`, empty `GROQ_API_KEY`, operational caps).
  - `backend/app/core/errors.py` & `logging.py`: Canonical `ErrorCode` enum, `AppError` hierarchy (`400/404/409/429/503`), secret redaction, `{error: {code, message, details}}` envelope, and UTC JSON logging.
  - `backend/app/contracts/models.py` & `protocols.py`: Frozen Pydantic v2 domain types (`EntityId = str` UUIDv4-validated, UTC ISO 8601 timestamps, relative POSIX paths, 1-based inclusive line spans) and 22 synchronous `@runtime_checkable` `Protocol` interfaces (including frozen storage repository stores).
  - `backend/app/storage/schema.py`: Frozen SQLAlchemy 2 schema (12 tables, native `Uuid(as_uuid=False)` PKs/FKs, cascades, uniqueness, check constraints, indexes).
  - `backend/app/api/schemas.py`, `health.py`, `main.py`: Frozen `/api/v1` DTOs with OpenAPI examples, CORS restricted to local origins, and `GET /api/v1/health` reporting accurate `not_configured` / `unavailable` / `ready` states without active DB/Chroma/Groq.
  - `frontend/`: Strict TypeScript + React 19 + Vite + Vitest shell with synchronized `contracts.ts` DTOs and `fetchHealth` client.
- **Spec Synchronizations**:
  - Updated `ARCHITECTURE.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, and `README.md` to record approved Phase 00 decisions.

## 2. Integration & Compatibility Notes
- **Backend imports**: Use absolute imports from `app.*` (e.g., `from app.contracts import SourceFile, Parser`, `from app.core import Settings, AppError`).
- **Sync-to-API boundary**: FastAPI routes use synchronous `def` handlers (AnyIO threadpool) or explicit threadpool offloading for synchronous domain/storage protocols.
- **Frontend-to-backend boundary**: Frontend communicates exclusively with `/api/v1/*` using `snake_case` wire DTOs in `frontend/src/types/contracts.ts`, mapped to internal `camelCase` view models.

## 3. Verification Report

### Environment
- OS: Windows (`win32`)
- Python: `3.12.16` (`backend/.venv/Scripts/python.exe`)
- Node / npm: `v25.9.0` / `11.1.0`

### Initial Failures & Fixes Applied During Review
1. `test_health_configured_without_verified_probe_reports_unavailable_not_ready` failed because `get_health` used `Depends(get_settings)` instead of `request.app.state.settings`; fixed via `_get_app_settings(request)` in `backend/app/api/health.py`.
2. `test_settings_rejects_default_hits_exceeding_max_hits` failed because `@field_validator` ran before `max_search_hits` was parsed; fixed via `@model_validator(mode="after")` in `backend/app/core/config.py`.
3. `test_all_frozen_protocols_are_runtime_checkable` raised `NameError` for missing `SummaryService` import in `backend/tests/unit/test_contracts.py`; fixed import block.
4. `test_fixtures_contain_no_real_secret_tokens` hit `UnicodeDecodeError` scanning `__pycache__/*.pyc` files; fixed to skip `__pycache__` and `.pyc` files.
5. Ruff reported 17 style/import errors (subsequently 2 `I001` errors due to `[tool.ruff] src = ["app", "tests"]`); fixed line lengths, `UP046`, `B008`, and `[tool.ruff] src = ["."]`.

### Passing Rerun & Final Command Results
- **Git root check** (`c:\Users\nitin\Projects\CodebaseIntelligence`):
  - `git rev-parse --show-toplevel` -> `C:/Users/nitin/Projects/CodebaseIntelligence` (**PASS**)
- **Backend** (`c:\Users\nitin\Projects\CodebaseIntelligence\backend`):
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **38 passed, 1 warning in 2.50s** (0 failed, 0 skipped; warning is Starlette `httpx2` deprecation notice) (**PASS**)
  - `.venv\Scripts\ruff.exe check app tests` -> **Passed (0 errors)** (**PASS**)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 21 source files** (**PASS**)
- **Frontend** (`c:\Users\nitin\Projects\CodebaseIntelligence\frontend`):
  - `npm test -- --run` -> **1 test file passed, 3 tests passed (`tests/App.test.tsx`)** (**PASS**)
  - `npm run typecheck` -> **`tsc -b --noEmit` exited cleanly (0 errors)** (**PASS**)
  - `npm run build` -> **`tsc -b && vite build` built 30 modules in 1.10s** (**PASS**)

### Manual Checks
- `[x]` Verified `git rev-parse --show-toplevel` isolates `CodebaseIntelligence` from parent directory Git repo.
- `[ ]` Optional live browser smoke check (`uvicorn` + `vite` at `http://127.0.0.1:5173`): not executed (all automated health API and frontend shell tests passed via `TestClient` and Vitest).

## 4. Known Limitations (Phase 00 Boundary)
- No repository ingestion, AST parsing, vector indexing, retrieval, LLM calls, migrations, or feature UI implemented yet (by Phase 00 design).
- PostgreSQL / Docker are not installed on the current machine (required starting in Phase 05, not Phase 00).

## 5. Context Required for Next Phase (Phase 01 — Local ingestion to baseline RAG)
- **Next eligible phase**: `01` (Phase 00 is `VERIFIED`; create a baseline Phase 00 Git commit before starting Phase 01).
- **Shared docs**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `prompts/01-vertical-slice.md`, `documentation/phases/00-foundation.md`.
- **Actual source & contracts**: `backend/pyproject.toml`, `backend/.env.example`, `backend/app/core/config.py`, `backend/app/core/errors.py`, `backend/app/core/logging.py`, `backend/app/contracts/models.py`, `backend/app/contracts/protocols.py`, `backend/app/contracts/__init__.py`, `backend/app/storage/schema.py`, `backend/app/api/schemas.py`.
- **Fixtures & tests**: `backend/tests/fixtures/contracts_fixtures.py`, `backend/tests/unit/test_contracts.py`, `backend/tests/unit/test_config_and_errors.py`.
- **Blockers**: None for Phase 01.
