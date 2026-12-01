# Project manifest — actual state
Status: PHASE 10 VERIFIED (Phases 00–10 COMPLETE & VERIFIED). All phases from Foundation (00) through Evaluation, Hardening & Portfolio Release (10) are implemented and verified across backend Ruff/Mypy/128 pytest (with PostgreSQL 16.16 `codeintel_test`), frontend TypeScript/20 Vitest/Vite build, live full-stack Chrome browser E2E, Track A + Track B `eval-p10-v1` benchmarks (`--mode deterministic` & `--mode real-embedder` with `BAAI/bge-small-en-v1.5`), and Phase 10 security/hygiene audit; optional `--mode live-llm` and live Groq smoke tests remain `NOT RUN`.

## Update after each phase
Record date/commit, phase status, actual file tree delta, implemented module responsibilities, public signatures and DTOs, schema/migration versions, dependency versions, configuration names (never values), decisions and deviations, integration status, tests executed and results, manual verification, known limitations and next eligible phase. Parallel tasks submit deltas to integrator rather than editing this file concurrently. Remove stale statements; retain decision history. Never mark a planned feature implemented or a test passed without evidence.

## Current baseline
- Date: 2026-12-01
- Git root: `C:/Users/nitin/Projects/CodebaseIntelligence`
- Latest committed baseline: `ae2acec` (`Phase 06 completed`; Phases 00–06 committed and verified).
- Python environment: `3.12.16` in `backend/.venv` (`requires-python = ">=3.12,<3.13"`), global Python `3.13.1` untouched.
- Node environment: Node `v25.9.0`, npm `11.1.0` in `frontend/`.

## Phase status register
| Phase | Status | Evidence / report |
|---|---|---|
| 00 | VERIFIED | [00-foundation.md](documentation/phases/00-foundation.md) — 38 backend pytest passed, Ruff clean, Mypy clean (21 files), 3 Vitest passed, TS typecheck & Vite build passed |
| 01 | VERIFIED | [01-vertical-slice.md](documentation/phases/01-vertical-slice.md) — 58 backend pytest passed, Ruff clean, Mypy clean (30 files), real CPU `BAAI/bge-small-en-v1.5` retrieval smoke check passed; optional live Groq smoke check `NOT RUN` |
| 02 | VERIFIED | [02-static-analysis.md](documentation/phases/02-static-analysis.md) — 67 backend pytest passed, Ruff clean, Mypy clean (34 files) |
| 03 | VERIFIED | [03-hybrid-retrieval.md](documentation/phases/03-hybrid-retrieval.md) — 76 backend pytest passed, Ruff clean, Mypy clean (39 files) |
| 04 | VERIFIED | [04-integrate-analysis.md](documentation/phases/04-integrate-analysis.md) — 86 backend pytest passed, Ruff clean, Mypy clean (40 files), real CPU `demo_cli --mode integrated` smoke check passed |
| 05 | VERIFIED | [05-persistence.md](documentation/phases/05-persistence.md) — 99 backend pytest passed (with real PostgreSQL 16.16 `codeintel_test`), Ruff clean, Mypy clean (46 files), Alembic `0001_initial_schema` verified on dev & test, symmetric DB role isolation verified, frontend `typecheck` & 3 Vitest passed |
| 06 | VERIFIED | [06-intelligence.md](documentation/phases/06-intelligence.md) — 113 backend pytest passed (including unit + PostgreSQL 16.16 `codeintel_test` integration), Ruff clean, Mypy clean (52 files) |
| 07 | VERIFIED | [07-frontend.md](documentation/phases/07-frontend.md) — `npm run typecheck` passed, `18` Vitest tests (`5` files) passed, `npm run build` passed (`6.63s`), all 6 Chrome DevTools Mock API flows & desktop/mobile responsive checks passed |
| 08 | VERIFIED | [08-backend-integration.md](documentation/phases/08-backend-integration.md) — Ruff clean, Mypy clean, 116 pytest passed (with PostgreSQL 16.16 `codeintel_test`), Uvicorn `/api/v1/health` (`ok`) & all 15 `/api/v1/docs` routes verified |
| 09 | VERIFIED | [09-full-integration.md](documentation/phases/09-full-integration.md) — Backend Ruff/Mypy/pytest, Frontend typecheck/Vitest/build, and live Chrome full-stack E2E (ingest, explorer, graph, search, consent guards, reindex, Uvicorn restart + lazy BM25, responsive, detached delete) passed; optional live Groq `NOT RUN` |
| 10 | VERIFIED | [10-evaluation-release.md](documentation/phases/10-evaluation-release.md) — Ruff clean, Mypy clean (57 files), 128 backend pytest passed, 20 frontend Vitest & build passed, `eval-p10-v1` deterministic & CPU `BAAI/bge-small-en-v1.5` Track A/B benchmarks & security audits passed; optional `--mode live-llm` `NOT RUN` |

## Actual files and interfaces
- **Phase 00 (frozen & verified)**: `.gitignore`, `compose.yaml`, `README.md`, `backend/pyproject.toml`, `backend/.env.example`, `backend/app/{main.py,core/*,contracts/*,storage/schema.py,api/*}`, `frontend/*`.
- **Phase 01 (verified)**: `backend/app/ingestion/local.py`, `backend/app/parsing/chunker.py`, `backend/app/retrieval/{embedder.py,vector_index.py}`, `backend/app/llm/groq_provider.py`, `backend/app/services/vertical_slice.py` (preserved intact).
- **Phase 02 (verified)**: `backend/app/parsing/{ast_parser.py,symbol_chunker.py,__init__.py}`, `backend/app/graph/{builder.py,query.py,__init__.py}`.
- **Phase 03 (verified)**: `backend/app/retrieval/{tokenizer.py,keyword_index.py,reranker.py,graph_expander.py,hybrid.py,__init__.py}`.
- **Phase 04 modules (verified)**:
  - `backend/app/storage/memory.py` — added `InMemorySymbolStore` (`SymbolStore`), `InMemoryGraphStore` (`GraphStore` + `GraphQuery`), extended `InMemoryStorageBundle`.
  - `backend/app/intelligence/baseline_rag.py` — added optional `retriever: Retriever | None = None` on `BaselineRAGOrchestrator`.
  - `backend/app/services/analysis_engine.py` — `AnalysisResult`, `AnalysisFailureRecord`, `IntegratedAnalysisEngine` (staging lifecycle, compensating cleanup, cleanup-failure tracking, `reindex` snapshot retention).
  - `backend/app/services/__init__.py`, `backend/app/services/demo_cli.py` — exports & `--mode integrated|baseline`.
- **Phase 04 tests**:
  - `backend/tests/unit/test_memory_stores_and_rag_paths.py`
  - `backend/tests/integration/test_integrated_analysis.py`
- **Phase 05 modules (`VERIFIED`)**:
  - **Approved Decision 3 Contract Delta**: `JobRow.repo_id` (`ondelete="SET NULL"`, `nullable=True`), `Job.repo_id: EntityId | None`, `JobStatusResponse.repo_id: EntityId | None`, `JobStatusDTO.repo_id: EntityId | null` (`RepositoryJobAcceptedResponse.repo_id` remains non-null).
  - **Dependencies & Config**: `backend/pyproject.toml` (`alembic>=1.14.0,<2.0.0`, `httpx>=0.28.0,<1.0.0` runtime), `backend/app/core/config.py` (`test_database_url`, `db_pool_size=5`, `db_max_overflow=2`, `max_concurrent_jobs=1`, `max_queued_jobs=10`, `github_request_timeout_seconds=60`, `github_max_archive_bytes=52428800`), `backend/.env.example`.
  - **Migrations & Persistence**: `backend/alembic.ini`, `backend/migrations/{env.py,script.py.mako,versions/0001_initial_schema.py}`, `backend/app/storage/{database.py,postgres.py,__init__.py}` (`PostgresStorageBundle`, 9 PostgreSQL store adapters, `postgres_database_probe`).
  - **Ingestion & Lifecycle Services**: `backend/app/ingestion/{common.py,github.py,local.py,__init__.py}` (`GitHubRepositoryReader`), `backend/app/services/{snapshot_retriever.py,analysis_lifecycle.py,analysis_engine.py,__init__.py}` (`ConflictError`, `SnapshotAwareRetriever`, `PostgresAnalysisService`, `recover_on_startup`, `StartupRecoveryReport`).
- **Phase 05 tests (`VERIFIED`)**:
  - `backend/tests/unit/test_github_ingestion.py`
  - `backend/tests/unit/test_database_probe_and_bm25_lifecycle.py`
  - `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`
- **Mirrored documentation**:
  - `documentation/phases/{04-integrate-analysis.md,05-persistence.md,06-intelligence.md}` and `documentation/code/...` for all Phase 04, Phase 05, and Phase 06 files.
- **Phase 06 modules (`VERIFIED`)**:
  - `backend/app/core/config.py` & `backend/.env.example` — added `llm_max_retries=2`, `llm_max_retry_delay_seconds=10`, `llm_max_output_tokens=2048`, `max_tool_calls_per_turn=12`, `max_consecutive_invalid_tool_calls=3`, `max_tool_response_chars=4000`, `max_qa_context_chars=16000`, `max_qa_turn_tokens=24000`, `max_summary_batch_chars=10000`, `max_summary_llm_calls=50`, `max_summary_total_tokens=200000`, `summary_prompt_version="p06-v1"`.
  - `backend/app/storage/memory.py` — added `InMemorySummaryStore`, `InMemoryReportStore`, and `InMemoryStorageBundle.{summaries,reports}`.
  - `backend/app/llm/{groq_provider.py,__init__.py}` — `max_retries=0` on Groq SDK client, bounded transient retry loop with `Retry-After` clamp, `INVALID_TOOL_ARGUMENTS_KEY` malformed JSON sentinel, empty choice guard, tool-less `response_format` isolation.
  - `backend/app/intelligence/{budgets.py,prompts.py,tools.py,orchestrator.py,summarizer.py,reporter.py,__init__.py}` — `ToolCallingOrchestrator` (`Orchestrator`), `HierarchicalSummaryService` (`SummaryService`), `HierarchicalSummarySummarizer`, `SnapshotToolRegistry`, `ObservedSpanTracker`, `ExecutionBudgetTracker`.
- **Phase 06 tests (`VERIFIED`)**:
  - `backend/tests/unit/test_llm_retries_and_validation.py`
  - `backend/tests/unit/test_tool_orchestrator.py`
  - `backend/tests/unit/test_hierarchical_summarizer_and_reports.py`
  - `backend/tests/integration/test_phase06_intelligence_postgres.py`
- **Phase 07 frontend modules (`VERIFIED`)**:
  - **Dependencies (`frontend/package.json`)**: `@xyflow/react` (`^13.0.3`), `react-markdown` (`^10.1.0`), `lucide-react` (`^1.85.0`).
  - **Contracts & API (`frontend/src/`)**: `types/contracts.ts` (`SnapshotSummaryDTO`, `RepositoryDetailDTO`), `api/client.ts` (`CodeIntelApiClient`, `HttpCodeIntelApiClient`, timeout + `AbortController`, preserved `fetchHealth`), `api/mockFixtures.ts`, `api/mockClient.ts` (`MockCodeIntelApiClient`), `api/index.ts` (`VITE_USE_MOCK_API`).
  - **Hooks, Utils & UI**: `hooks/useJobPoller.ts`, `utils/{fileTree.ts,safeMarkdown.tsx}`, `components/StatusBadge.tsx`, `features/repositories/{RepositoryModal.tsx,JobProgressBanner.tsx}`, `features/overview/OverviewPanel.tsx`, `features/explorer/CodeExplorerPanel.tsx`, `features/graph/GraphExplorerPanel.tsx`, `features/search/SearchPanel.tsx`, `features/chat/ChatPanel.tsx`, `features/report/ReportPanel.tsx`, `App.tsx`, `index.css`.
- **Phase 07 frontend tests (`VERIFIED`)**:
  - `frontend/tests/App.test.tsx` (preserved Phase 00 tests)
  - `frontend/tests/apiClientAndMock.test.ts`
  - `frontend/tests/repositoryAndJobs.test.tsx`
  - `frontend/tests/explorerAndGraph.test.tsx`
  - `frontend/tests/searchChatAndReport.test.tsx`
- **Phase 08 API & integration modules (`VERIFIED`)**:
  - `backend/app/api/dependencies.py` (`AppContainer`, `build_container`, `shutdown_container`, probe factories, dependency providers)
  - `backend/app/api/routes/{__init__.py,repositories.py,jobs.py,snapshots.py}` (all 15 frozen `/api/v1` endpoints)
  - `backend/app/main.py` (`lifespan`, `recover_on_startup`, router registration, optional `container` injection)
  - `backend/app/services/analysis_lifecycle.py` (`PostgresAnalysisService.submit_report`, `_run_report_worker`, `_active_report_snapshots`)
- **Phase 08 tests (`VERIFIED`)**:
  - `backend/tests/integration/test_phase08_api_integration.py`
- **Phase 09 full-stack integration & setup (`VERIFIED`)**:
  - `frontend/src/App.tsx` (race-safe `handleTerminalJob`, `selectedRepoIdRef`/`activeSnapshotIdRef`, `handleReportSynced`)
  - `frontend/src/features/report/ReportPanel.tsx` (`onReportSynced` propagation strictly after `GET /report`)
  - `frontend/.env.example` (`VITE_USE_MOCK_API=false`, `VITE_API_BASE_URL=`)
  - `README.md` (complete local setup, migrations, single-worker FastAPI + Vite HTTP startup, consent, troubleshooting)
- **Phase 09 tests (`VERIFIED`)**:
  - `frontend/tests/fullstackContractSmoke.test.tsx`
  - `backend/tests/integration/test_phase09_fullstack_wiring.py`
- **Phase 10 evaluation, hardening & release artifacts (`VERIFIED`)**:
  - `backend/tests/evaluation/{__init__.py,benchmark_dataset.py,runner.py,test_benchmark_evaluation.py}` (`eval-p10-v1` 42-query Track A + Track B benchmark runner & tests)
  - `backend/tests/unit/test_security_and_hardening_audit.py` (traversal, zip-slip, secret exclusion, consent gate, prompt-injection escaping, forged citation stripping, template hygiene)
  - `documentation/release/DEMO_AND_INTERVIEW_GUIDE.md`, updated `README.md`, `documentation/phases/10-evaluation-release.md`, and mirrored `documentation/code/...` entries.

## Decisions and deviations
1. Phase 04 preserves `VerticalSliceService` intact alongside `IntegratedAnalysisEngine`.
2. `BaselineRAGOrchestrator` accepts optional `retriever: Retriever | None = None` without changing legacy behavior or silently falling back on injected retriever failures.
3. Temporary `InMemorySymbolStore` and `InMemoryGraphStore` enforce snapshot isolation in memory until Phase 05 PostgreSQL implementation.
4. Recoverable malformed Python syntax errors emit `ParseDiagnostic(severity="error")` and fall back to `BaselineLineChunker`; unrecoverable pipeline failures mark the snapshot `FAILED`, run compensating cleanup on Chroma/BM25, record cleanup failures separately in `AnalysisFailureRecord`, and preserve prior `READY` `active_snapshot_id`.
5. Successful `reindex()` retains superseded `READY` snapshots isolated by `snapshot_id` until Phase 05 retention/cleanup jobs.
6. **Phase 05 Decision 3 Contract Change**: `JobRow.repo_id` uses `nullable=True, ondelete="SET NULL"`, `Job.repo_id` / `JobStatusResponse.repo_id` / `JobStatusDTO.repo_id` allow `None` so completed asynchronous `delete` jobs stay queryable by `job_id`; `JobStore.create` still requires non-null `repo_id` on new submissions and `RepositoryJobAcceptedResponse.repo_id` stays non-null.
7. **Phase 05 Environment & Retrieval**: Native PostgreSQL 16.16 (`codeintel_app`/`codeintel_dev` and `codeintel_test_app`/`codeintel_test`) without mandatory Docker/WSL 2; strict immutable GitHub commit SHA resolution via API before ZIP download; `SnapshotAwareRetriever` service-layer wrapper for lazy BM25 rebuild from PostgreSQL chunks; `main.py` and `health.py` deferred to Phase 08.
8. **Phase 06 Intelligence Architecture**: Preserves `BaselineRAGOrchestrator` intact for Phase 10 evaluation while introducing `ToolCallingOrchestrator` (`Orchestrator`) and `HierarchicalSummaryService` (`SummaryService`) using canonical `model@prompt_version` cache identity (`model@p06-v1`), `.` root-module convention, `ObservedSpanTracker` truncated-excerpt citation enforcement, non-shadowing `Report` failure handling, and HTML escaping in rendered Markdown reports.

## Pending file operations / integration proposals
- Pending Phase 10 evaluation suite, comparative retrieval benchmark, and release verification.
- **Phase 07 Frontend Design & Security**: Uses `@xyflow/react` with deterministic column-by-kind layout (`file` -> `module` -> `symbol`), CommonMark-safe `react-markdown` (`skipHtml`, `rehype-raw` omitted, no `remark-gfm` needed for Phase 06 reports, remote image requests blocked, `javascript:`/`data:` URLs blocked), sequential timeout-based `useJobPoller`, snapshot-isolated client-local chat history (max 20 messages / 4000 chars), and explicit `VITE_USE_MOCK_API` / runtime mode switch defaulting to HTTP without silent fallback.
- **Phase 08 API Composition & Graph Filtering**: Reuses `PostgresAnalysisService` executor for `JobKind.REPORT` / `JobStage.REPORTING` jobs (`POST /snapshots/{id}/report` -> `202`); `GET /snapshots/{id}/graph` accepts both `EdgeKind` and `GraphNodeKind` cleanly; empty `DATABASE_URL` yields `container=None` (`not_configured` health, `503` data routes), while uninitialized/unreachable DB returns sanitized `503` without auto-running Alembic migrations.
- **Phase 09 Integration Path**: Relative `/api/v1` requests via Vite dev proxy (`frontend/vite.config.ts`) remain the default development path (`VITE_API_BASE_URL=""`, `VITE_USE_MOCK_API=false`), with direct loopback CORS requests supported via `VITE_API_BASE_URL=http://127.0.0.1:8000`.

## Verification evidence
- **Phases 00–03 (VERIFIED)**: `76` backend pytest passed (`3.09s`), Ruff `0` errors, Mypy `0` errors (`39` files), `3` frontend Vitest passed, TS typecheck & Vite build passed.
- **Phase 04 (`2026-11-30`, VERIFIED in `backend/`)**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **86 passed in 3.52s** (0 failed, 0 skipped)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 40 source files**
  - Manual real CPU `demo_cli --mode integrated` on `phase02_python_repo` -> **PASSED** (`symbols: 13`, `chunks: 15`, `edges: 24`, `diagnostics: 0`, top hit `pkg/core/auth_service.py` `20..35` via `hybrid`).
- **Phase 06 (`2026-12-01`, VERIFIED)**:
  - `.venv\Scripts\ruff.exe check app tests migrations` -> **All checks passed!**
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 52 source files**
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **113 passed in 9.55s** (0 failed, 0 skipped, including all Phase 06 unit tests and PostgreSQL 16.16 `codeintel_test` integration test).

- **Phase 07 (`2026-12-01`, VERIFIED)**:
  - `npm run typecheck` (`tsc -b --noEmit`) -> **PASSED** (0 errors).
  - `npx vitest run` -> **5 files passed (18 passed in 5.48s)**.
  - `npm run build` (`tsc -b && vite build`) -> **PASSED** (`2408` modules built in `6.63s`).
  - Chrome DevTools Mock API Mode walkthrough (`http://127.0.0.1:5173`) -> **PASSED** (all 6 flows + `1280x800` desktop & `390x844` mobile layout verified with 0 JS runtime errors; `evaluate_script` blocked by user rule so attribute/layout assertions checked via accessibility snapshots & screenshots).

- **Phase 08 (`2026-12-02`, VERIFIED)**:
  - `.venv\Scripts\ruff.exe check app tests migrations` -> **PASSED**
  - `.venv\Scripts\mypy.exe app` -> **PASSED**
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **PASSED** (116 collected tests including `test_phase08_api_integration.py` against `codeintel_test`)
  - Live Uvicorn (`app.main:app` on `127.0.0.1:8000`) -> `/api/v1/health` returned `status="ok"` (`database="ready"`, `vector_store="ready"`, `llm_provider="not_configured"`); `/api/v1/docs` exposed all 15 frozen endpoints (`1 health`, `5 repositories`, `1 jobs`, `8 snapshots`).

- **Phase 09 (`2026-12-02`, VERIFIED)**:
  - Backend: `.venv\Scripts\ruff.exe check app tests migrations`, `.venv\Scripts\mypy.exe app`, and `.venv\Scripts\python.exe -m pytest tests -v` -> **PASSED**.
  - Frontend: `npm run typecheck`, `npx vitest run`, and `npm run build` -> **PASSED**.
  - Live Chrome Full-Stack E2E (`http://127.0.0.1:5173` <-> `http://127.0.0.1:8000` with PostgreSQL 16 + Chroma + `BAAI/bge-small-en-v1.5`) -> **PASSED** across Pass 1 (ingest, overview, explorer, graph, search, consent guards), Pass 2A (file add + reindex to v2), and Pass 2B (Uvicorn restart persistence, lazy BM25 rebuild, `1280x800` & `390x844` responsive check, confirmed delete with `repo_id=null`). Optional live Groq smoke test -> **NOT RUN** (external LLM unconfigured).

- **Phase 10 (`2026-12-02`, VERIFIED)**:
  - Backend: `.venv\Scripts\ruff.exe check app tests migrations` clean; `.venv\Scripts\mypy.exe app` clean (57 source files); `.venv\Scripts\python.exe -m pytest tests -v` -> **128 passed in 32.50s** (0 failed, 0 skipped).
  - Frontend: `npm run typecheck` clean; `npx vitest run` -> **6 files, 20 passed (`7.12s`)**; `npm run build` clean (`2408` modules in `7.81s`).
  - Benchmarks (`eval-p10-v1`, 42 queries: 36 answerable + 6 unanswerable): `--mode deterministic` (`hybrid_rrf_rerank` MRR `0.6407`, `agentic_tool_orchestrator` resp rate `0.8611`, cit validity `1.0000`) & `--mode real-embedder` (`BAAI/bge-small-en-v1.5`: Track A `hybrid_rrf_noop` Recall@3 `0.5704`, Track B `hybrid_rag` & `agentic_tool_orchestrator` `0.8611` resp rate / `1.0000` abstention accuracy & citation validity) passed; `--mode live-llm` `NOT RUN`.

## Context Required for Next Phase
- **Project status**: Phases 00–10 complete; ready for portfolio release tagging/commits by repository owner.
- **Shared documents**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `README.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md,04-integrate-analysis.md,05-persistence.md,06-intelligence.md,07-frontend.md,08-backend-integration.md,09-full-integration.md}`, `prompts/10-evaluation-release.md`.
- **Actual source & contracts**: `backend/app/main.py`, `backend/app/contracts/*`, `backend/app/api/{dependencies.py,health.py,schemas.py,routes/*}`, `backend/app/storage/{schema.py,database.py,postgres.py,memory.py}`, `backend/app/ingestion/{common.py,local.py,github.py}`, `backend/app/services/{analysis_engine.py,snapshot_retriever.py,analysis_lifecycle.py,vertical_slice.py}`, `backend/app/intelligence/{baseline_rag.py,budgets.py,prompts.py,tools.py,orchestrator.py,summarizer.py,reporter.py,__init__.py}`, `backend/app/llm/{groq_provider.py,__init__.py}`, `backend/app/retrieval/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `backend/migrations/*`, `frontend/.env.example`, `frontend/src/**/*`, `frontend/tests/*`.
- **Blockers / pending**: None for Phases 00–09 (`llm_provider` live Groq test remains optional/opt-in).
