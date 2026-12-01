# Project manifest — actual state
Status: PHASE 06 VERIFIED (Phases 00–06 VERIFIED). Phase 06 Advanced AI Intelligence (`ToolCallingOrchestrator`, `HierarchicalSummaryService`, bottom-up `FILE`->`MODULE`->`REPOSITORY` summarization, `SnapshotToolRegistry`, `ObservedSpanTracker`, `ExecutionBudgetTracker`, hardened `GroqLLMProvider`, `InMemorySummaryStore`/`InMemoryReportStore`, and Phase 06 config defaults) is verified with `113 passed in 9.55s`, Ruff clean, and Mypy clean across 52 source files. Phase 07 (`prompts/07-frontend.md`) is eligible to start; Phase 08 awaits Phase 07 verification.

## Update after each phase
Record date/commit, phase status, actual file tree delta, implemented module responsibilities, public signatures and DTOs, schema/migration versions, dependency versions, configuration names (never values), decisions and deviations, integration status, tests executed and results, manual verification, known limitations and next eligible phase. Parallel tasks submit deltas to integrator rather than editing this file concurrently. Remove stale statements; retain decision history. Never mark a planned feature implemented or a test passed without evidence.

## Current baseline
- Date: 2026-12-01
- Git root: `C:/Users/nitin/Projects/CodebaseIntelligence`
- Latest committed baseline: `8df89b5` (`feat(phase-03): implement code tokenizer, BM25, RRF, reranker, and graph expansion`); Phases 04 and 05 are verified in the working tree and ready to commit.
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
| 07 | NOT STARTED | Eligible to start (depends on Phase 04) |
| 08 | NOT STARTED | None |
| 09 | NOT STARTED | None |
| 10 | NOT STARTED | None |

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
- Phase 08 must wire `postgres_database_probe`, `PostgresStorageBundle`, `PostgresAnalysisService`, `SnapshotAwareRetriever`, `recover_on_startup`, `ToolCallingOrchestrator`, and `HierarchicalSummaryService` into FastAPI lifespan and `/api/v1` routers (`app/main.py`, `app/api/health.py`, and new API routers).
- Phase 07 must sanitize rendered report Markdown / LLM prose safely (no raw HTML script execution).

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

## Context Required for Next Phase
- **Next eligible phases**: `07` ([prompts/07-frontend.md](prompts/07-frontend.md)); `08` ([prompts/08-api.md](prompts/08-api.md)) once `06` and `07` are verified.
- **Shared documents**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md,04-integrate-analysis.md,05-persistence.md,06-intelligence.md}`, `prompts/{07-frontend.md,08-api.md}`.
- **Actual source & contracts**: `backend/app/contracts/*`, `backend/app/storage/{schema.py,database.py,postgres.py,memory.py}`, `backend/app/ingestion/{common.py,local.py,github.py}`, `backend/app/services/{analysis_engine.py,snapshot_retriever.py,analysis_lifecycle.py,vertical_slice.py}`, `backend/app/intelligence/{baseline_rag.py,budgets.py,prompts.py,tools.py,orchestrator.py,summarizer.py,reporter.py,__init__.py}`, `backend/app/llm/{groq_provider.py,__init__.py}`, `backend/app/retrieval/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `backend/migrations/*`, `frontend/*`.
- **Blockers / pending**: None for Phases 00–06 (`backend/app/main.py` and `backend/app/api/health.py` live wiring intentionally deferred to Phase 08).
