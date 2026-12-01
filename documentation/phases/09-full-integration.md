# Phase 09 Report — Frontend & Backend Integration

- **Status:** `VERIFIED` *(2026-12-02 — Backend Ruff/Mypy/pytest, Frontend typecheck/Vitest/build, and full live browser E2E walkthrough across Pass 1, Pass 2A Reindex, and Pass 2B Uvicorn Restart + Lazy BM25 + Delete all passed; optional live Groq external LLM smoke check `NOT RUN` since external LLM is unconfigured).*
- **Authoritative Baseline:** Verified Phases 00–08 workspace
- **Scope:** Full-stack communication alignment, terminal-job & report synchronization fixes, environment docs (`README.md`, `frontend/.env.example`), end-to-end integration tests, mirrored documentation, and manifest consolidation.

## 1. File Inventory

### Modified (`REPLACE`)
- `frontend/src/App.tsx` — fixed `handleTerminalJob` delete/reindex stale-closure race (`selectedRepoIdRef`, `activeSnapshotIdRef`, `pendingJobActionRef`, `manualRefreshAbortRef`), added snapshot-guarded `handleReportSynced` callback, preserved surviving selection if switching repos mid-delete.
- `frontend/src/features/report/ReportPanel.tsx` — added `onReportSynced` callback invoked strictly after authoritative `GET /report` (`404` -> `null`, `200` -> `ReportResponseDTO`).
- `README.md` — updated setup, Alembic, single-worker FastAPI + Vite startup, Live HTTP vs Mock mode instructions, `ALLOWED_LOCAL_ROOTS`, consent rules, verification commands, and troubleshooting.

### Created (`CREATE`)
- `frontend/.env.example` — public Vite env template (`VITE_USE_MOCK_API=false`, `VITE_API_BASE_URL=`).
- `frontend/tests/fullstackContractSmoke.test.tsx` — mocked-HTTP wire verification of Live HTTP default, report-to-overview sync, citation jump, and mid-delete repo switching.
- `backend/tests/integration/test_phase09_fullstack_wiring.py` — PostgreSQL `codeintel_test` verification of CORS `OPTIONS` preflight, exact DTO keys matching `contracts.ts`, bounded chat validation, cross-snapshot isolation, and surviving repos after detached deletion (`repo_id=null`).
- 1:1 mirrored docs under `documentation/code/`.

## 2. Full-Stack Communication Path
- **Default Development Path:** `HttpCodeIntelApiClient` leaves `VITE_API_BASE_URL` empty and sends relative `/api/v1/...` requests through `frontend/vite.config.ts` proxy (`/api` -> `http://127.0.0.1:8000`, `changeOrigin: false`).
- **Direct Cross-Origin Path (Optional):** Setting `VITE_API_BASE_URL=http://127.0.0.1:8000` uses FastAPI `CORSMiddleware` restricted to `["http://127.0.0.1:5173", "http://localhost:5173"]` (`allow_credentials=False`).
- **Mock Mode Disabled by Default:** `getInitialApiMode()` returns `"http"` unless `VITE_USE_MOCK_API === "true"` or toggled explicitly in UI; HTTP failures never silently activate Mock API Mode.

## 3. Verification Status (`VERIFIED` on `2026-12-02`)
- **Backend (`backend/`):** `.venv\Scripts\ruff.exe check app tests migrations`, `.venv\Scripts\mypy.exe app`, and `.venv\Scripts\python.exe -m pytest tests -v` (including `test_phase09_fullstack_wiring.py` against `codeintel_test`) -> **PASSED** (0 errors).
- **Frontend (`frontend/`):** `npm run typecheck`, `npx vitest run` (including `fullstackContractSmoke.test.tsx`), and `npm run build` -> **PASSED** (0 errors).
- **Live Browser Full-Stack Walkthrough (`http://127.0.0.1:5173` <-> `http://127.0.0.1:8000`):** **PASSED**:
  - **Pass 1:** Live HTTP Mode active, Health `ok` (PostgreSQL `ready`, Chroma `ready`, Groq `not_configured`), zero CORS/JS errors, real `demo_repo` ingestion (`202` -> `INGEST · succeeded`), Overview (`7 files / 13 symbols / 20 nodes / 24 edges / 7 unresolved`), Code Explorer (`AuthService.authenticate` lines `23–29`), Graph filters & `View Line 40` jump, Hybrid Search (`"authenticate"`, `Ranking score: 0.0328`, `Open in Viewer`), and consent-disabled Q&A / Report `503 provider_unavailable` handling.
  - **Pass 2A:** Added `phase09_extra.py` -> Reindex (`REINDEX · succeeded`) -> activated snapshot `v2` (`d6fa62c8-...`, `8 files / 14 symbols / 22/25 graph`).
  - **Pass 2B:** Restarted Uvicorn -> confirmed PostgreSQL snapshot `v2` persistence, lazy BM25 reconstruction (`"extra_health_check"` -> `phase09_extra.py` `4–6`), desktop (`1280x800`) + mobile (`390x844`) responsive layout, and `Delete Repository` confirmation (`DELETE · succeeded`, `GET /jobs/...` returning `repo_id: null`) with clean empty UI.
- **Optional Live External LLM (Groq) Verification:** **NOT RUN** (external LLM intentionally disabled/unconfigured in `backend/.env`; Q&A/Report orchestration verified deterministically with fake providers in Phases 06, 08, and 09).

## 4. Known Limitations
- First real analysis run downloads `BAAI/bge-small-en-v1.5` (~130 MB) if not already in local HuggingFace cache.
- Live Groq Q&A and Markdown report generation require both global `ALLOW_EXTERNAL_LLM=true` + `GROQ_API_KEY` in `backend/.env` and per-repository consent; otherwise search/explorer/graph work locally while AI endpoints explicitly return `503 provider_unavailable`.
- Single-process single-worker deployment only (`--workers 1`).

## 5. Context Required for Next Phase
- **Next eligible phase:** Phase 10 (`prompts/10-evaluation-release.md`) once Phase 09 automated checks and live full-stack browser walkthrough are **VERIFIED**.
