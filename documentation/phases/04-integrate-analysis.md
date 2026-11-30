# Phase 04 — Integrate Static Analysis and Retrieval

**Status:** `VERIFIED`  
**Baseline:** Phase 03 commit `8df89b5` (ready for Phase 04 commit)

## 1. Summary of Changes & Approved Decisions
- **Baseline Preservation (`backend/app/services/vertical_slice.py`)**:
  - Kept `VerticalSliceService` intact for Phase 01 regression testing and Phase 10 comparative evaluation.
- **Temporary In-Memory Stores Extended (`backend/app/storage/memory.py`)**:
  - Added `InMemorySymbolStore` (`SymbolStore`, enforcing snapshot isolation via `FileStore`) and `InMemoryGraphStore` (`GraphStore` + `GraphQuery`, backed by `NetworkXGraphQuery` with defensive copying and `snapshot_id` validation), extending `InMemoryStorageBundle`.
- **Orchestrator Retriever Injection (`backend/app/intelligence/baseline_rag.py`)**:
  - Added optional `retriever: Retriever | None = None` to `BaselineRAGOrchestrator.__init__`, preserving backward compatibility (`retriever=None` uses `embedder` + `vector_index`) and propagating unexpected failures from injected `Retriever`s without silent fallback.
- **Integrated Analysis Engine & CLI (`backend/app/services/analysis_engine.py`, `__init__.py`, `demo_cli.py`)**:
  - Created `IntegratedAnalysisEngine` composing `LocalRepositoryReader`, `PythonASTParser`, `SymbolAwareChunker` (fallback `BaselineLineChunker`), `StaticGraphBuilder`, `NetworkXGraphQuery`, `InMemoryBM25KeywordIndex`, `LocalSentenceTransformerEmbedder`, `ChromaVectorIndex`, `HybridRetriever` + `GraphContextExpander`, and `BaselineRAGOrchestrator` strictly via frozen protocols.
  - Enforces staged `STAGING` -> `READY` lifecycle and `active_snapshot_id` atomic promotion only after all stages succeed.
  - Malformed Python files record `ParseDiagnostic(severity="error")`, fall back to `BaselineLineChunker`, and do not fail healthy files.
  - Unrecoverable failures mark the staged snapshot `FAILED`, run idempotent compensating cleanup on Chroma and BM25 independently, record cleanup failures separately in `AnalysisFailureRecord`, preserve any previous `READY` `active_snapshot_id`, and reject queries against `FAILED`/`STAGING` snapshots (`SnapshotNotReadyError`).
  - Successful `reindex()` allocates a fresh `snapshot_id`, updates `active_snapshot_id`, and retains historical `READY` snapshots isolated by `snapshot_id`.
  - Updated `demo_cli.py` with `--mode integrated|baseline`.

## 2. Verification Report

### Automated Verification (`2026-11-30`)
- **Working Directory**: `c:\Users\nitin\Projects\CodebaseIntelligence\backend`
- **Initial Failures & Fixes Applied**:
  - Fixed `mypy` `comparison-overlap` in `app/services/analysis_engine.py:315` via `id(self._graph_query) != id(self._graphs)`.
  - Updated `test_integrated_analysis.py` to test `SymbolKind.CLASS`/`FUNCTION` (matching `SymbolAwareChunker`'s cohesive class chunking on `AuthService`), reset failure toggles before verifying prior snapshot health, and assert strict `snapshot_id` non-mixing on `snap_v1` vs `snap_v2`.
- **Passing Final Commands**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **86 passed in 3.52s** (0 failed, 0 skipped; covers all 76 Phase 00–03 regression tests plus 10 Phase 04 store/orchestrator/integration tests) (**PASS**)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors) (**PASS**)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 40 source files** (**PASS**)

### Manual / Real-Model Smoke Verification (`2026-11-30`)
- **Integrated CPU `BAAI/bge-small-en-v1.5` + AST + Graph + Hybrid Retrieval (`PASS`)**:
  - Command: `.venv\Scripts\python.exe -m app.services.demo_cli --mode integrated --root tests/fixtures --repo phase02_python_repo --question "How does authenticate validate username?"`
  - Observed result: `"mode": "integrated_offline_retrieval_only"`, `symbols: 13`, `chunks: 15`, `edges: 24`, `diagnostics: 0`; top hit #1 `pkg/core/auth_service.py` (`20..35`, `method: "hybrid"`, `score: 0.0328`), followed by `pkg/shared/utils.py` (`8..10`, `method: "vector"`, `score: 0.0161`).
- **Optional Opt-In Live Groq Check**: `NOT RUN` (`ALLOW_EXTERNAL_LLM=false`).

## 3. Known Limitations & Next Phase Handover
- Historical `READY` snapshots retained on `reindex()` remain in RAM and Chroma until Phase 05 introduces persistent PostgreSQL storage, background job lifecycle, and retention/deletion cleanup jobs.
- **Next eligible phases**: `05` (PostgreSQL persistence & jobs), `06` (Summaries, reports & tool orchestration), and `07` (React dashboard & explorer) — can run sequentially or in parallel on isolated branches with manifest deltas.
- **Shared docs**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md,04-integrate-analysis.md}`, `prompts/{05-persistence.md,06-intelligence.md,07-frontend.md}`.
- **Actual source**: `backend/app/contracts/*`, `backend/app/storage/{schema.py,memory.py}`, `backend/app/services/{analysis_engine.py,vertical_slice.py}`, `backend/app/intelligence/baseline_rag.py`, `backend/app/retrieval/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `frontend/*`.
- **Blockers**: None for Phases 05, 06, and 07 (note: PostgreSQL/Docker will be required for Phase 05 live DB migration tests).
