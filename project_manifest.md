# Project manifest — actual state
Status: PHASE 04 VERIFIED. Phases 00 (`55830cb`), 01 (`4c7de7e`), 02 (`4258bbf`), 03 (`8df89b5`), and 04 (`IntegratedAnalysisEngine`, extended temporary symbol/graph memory stores, optional `Retriever` support on `BaselineRAGOrchestrator`, updated `demo_cli.py`, and integration tests) are verified. Phases 05, 06, and 07 are now eligible to begin upon user approval.

## Update after each phase
Record date/commit, phase status, actual file tree delta, implemented module responsibilities, public signatures and DTOs, schema/migration versions, dependency versions, configuration names (never values), decisions and deviations, integration status, tests executed and results, manual verification, known limitations and next eligible phase. Parallel tasks submit deltas to integrator rather than editing this file concurrently. Remove stale statements; retain decision history. Never mark a planned feature implemented or a test passed without evidence.

## Current baseline
- Date: 2026-11-30
- Git root: `C:/Users/nitin/Projects/CodebaseIntelligence`
- Latest committed baseline: `8df89b5` (`feat(phase-03): implement code tokenizer, BM25, RRF, reranker, and graph expansion`); Phase 04 changes are verified in the working tree and ready to commit.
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
| 05 | NOT STARTED | Eligible to start (depends on Phase 04) |
| 06 | NOT STARTED | Eligible to start (depends on Phase 04) |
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
- **Mirrored documentation**:
  - `documentation/phases/04-integrate-analysis.md` and `documentation/code/backend/...` for all Phase 04 files.

## Decisions and deviations
1. Phase 04 preserves `VerticalSliceService` intact alongside `IntegratedAnalysisEngine`.
2. `BaselineRAGOrchestrator` accepts optional `retriever: Retriever | None = None` without changing legacy behavior or silently falling back on injected retriever failures.
3. Temporary `InMemorySymbolStore` and `InMemoryGraphStore` enforce snapshot isolation in memory until Phase 05 PostgreSQL implementation.
4. Recoverable malformed Python syntax errors emit `ParseDiagnostic(severity="error")` and fall back to `BaselineLineChunker`; unrecoverable pipeline failures mark the snapshot `FAILED`, run compensating cleanup on Chroma/BM25, record cleanup failures separately in `AnalysisFailureRecord`, and preserve prior `READY` `active_snapshot_id`.
5. Successful `reindex()` retains superseded `READY` snapshots isolated by `snapshot_id` until Phase 05 retention/cleanup jobs.

## Pending file operations / integration proposals
None.

## Verification evidence
- **Phases 00–03 (VERIFIED)**: `76` backend pytest passed (`3.09s`), Ruff `0` errors, Mypy `0` errors (`39` files), `3` frontend Vitest passed, TS typecheck & Vite build passed.
- **Phase 04 (`2026-11-30`, VERIFIED in `backend/`)**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **86 passed in 3.52s** (0 failed, 0 skipped)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 40 source files**
  - Manual real CPU `demo_cli --mode integrated` on `phase02_python_repo` -> **PASSED** (`symbols: 13`, `chunks: 15`, `edges: 24`, `diagnostics: 0`, top hit `pkg/core/auth_service.py` `20..35` via `hybrid`).

## Context Required for Next Phase
- **Next eligible phases**: `05` ([prompts/05-persistence.md](prompts/05-persistence.md)), `06` ([prompts/06-intelligence.md](prompts/06-intelligence.md)), and `07` ([prompts/07-frontend.md](prompts/07-frontend.md)). Recommend committing Phase 04 before starting.
- **Shared documents**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md,04-integrate-analysis.md}`, `prompts/{05-persistence.md,06-intelligence.md,07-frontend.md}`.
- **Actual source & contracts**: `backend/app/contracts/*`, `backend/app/storage/{schema.py,memory.py}`, `backend/app/services/{analysis_engine.py,vertical_slice.py}`, `backend/app/intelligence/baseline_rag.py`, `backend/app/retrieval/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `frontend/*`.
- **Blockers / pending**: None (note: PostgreSQL/Docker will be needed for Phase 05 live DB migration tests).
