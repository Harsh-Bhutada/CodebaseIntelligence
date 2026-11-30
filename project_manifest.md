# Project manifest — actual state
Status: PHASE 03 VERIFIED. Phases 00 (`55830cb`), 01 (`4c7de7e`), 02 (`4258bbf`), and 03 (code-aware tokenizer, in-process Okapi BM25 index, bounded rerankers, graph context expander, hybrid RRF retriever, offline tests, and mirrored docs) are verified. Phase 04 is now eligible to begin upon user approval.

## Update after each phase
Record date/commit, phase status, actual file tree delta, implemented module responsibilities, public signatures and DTOs, schema/migration versions, dependency versions, configuration names (never values), decisions and deviations, integration status, tests executed and results, manual verification, known limitations and next eligible phase. Parallel tasks submit deltas to integrator rather than editing this file concurrently. Remove stale statements; retain decision history. Never mark a planned feature implemented or a test passed without evidence.

## Current baseline
- Date: 2026-11-30
- Git root: `C:/Users/nitin/Projects/CodebaseIntelligence`
- Latest committed baseline: `4258bbf` (`feat(phase-02): add Python AST parser, symbol chunker, and NetworkX static graph`); Phase 03 changes are verified in the working tree and ready to commit.
- Python environment: `3.12.16` in `backend/.venv` (`requires-python = ">=3.12,<3.13"`), global Python `3.13.1` untouched.
- Node environment: Node `v25.9.0`, npm `11.1.0` in `frontend/`.

## Phase status register
| Phase | Status | Evidence / report |
|---|---|---|
| 00 | VERIFIED | [00-foundation.md](documentation/phases/00-foundation.md) — 38 backend pytest passed, Ruff clean, Mypy clean (21 files), 3 Vitest passed, TS typecheck & Vite build passed |
| 01 | VERIFIED | [01-vertical-slice.md](documentation/phases/01-vertical-slice.md) — 58 backend pytest passed, Ruff clean, Mypy clean (30 files), real CPU `BAAI/bge-small-en-v1.5` retrieval smoke check passed; optional live Groq smoke check `NOT RUN` |
| 02 | VERIFIED | [02-static-analysis.md](documentation/phases/02-static-analysis.md) — 67 backend pytest passed, Ruff clean, Mypy clean (34 files) |
| 03 | VERIFIED | [03-hybrid-retrieval.md](documentation/phases/03-hybrid-retrieval.md) — 76 backend pytest passed, Ruff clean, Mypy clean (39 files) |
| 04 | NOT STARTED | Eligible to start (depends on Phases 02 & 03) |
| 05 | NOT STARTED | None |
| 06 | NOT STARTED | None |
| 07 | NOT STARTED | None |
| 08 | NOT STARTED | None |
| 09 | NOT STARTED | None |
| 10 | NOT STARTED | None |

## Actual files and interfaces
- **Phase 00 (frozen & verified)**: `.gitignore`, `compose.yaml`, `README.md`, `backend/pyproject.toml`, `backend/.env.example`, `backend/app/{main.py,core/*,contracts/*,storage/schema.py,api/*}`, `frontend/*`.
- **Phase 01 (verified)**: `backend/app/ingestion/local.py`, `backend/app/parsing/chunker.py`, `backend/app/retrieval/{embedder.py,vector_index.py}`, `backend/app/storage/memory.py`, `backend/app/llm/groq_provider.py`, `backend/app/intelligence/baseline_rag.py`, `backend/app/services/{vertical_slice.py,demo_cli.py}`.
- **Phase 02 (verified)**: `backend/app/parsing/{ast_parser.py,symbol_chunker.py,__init__.py}`, `backend/app/graph/{builder.py,query.py,__init__.py}`.
- **Phase 03 modules (verified)**:
  - `backend/app/retrieval/tokenizer.py` — `tokenize_code`, `tokenize_chunk_document`.
  - `backend/app/retrieval/keyword_index.py` — `InMemoryBM25KeywordIndex` (`KeywordIndex`, `k1=1.5`, `b=0.75`, non-negative smoothed IDF).
  - `backend/app/retrieval/reranker.py` — `Reranker` protocol, `NoOpReranker`, `LexicalOverlapReranker`.
  - `backend/app/retrieval/graph_expander.py` — `GraphContextExpander` (`depth=1`, `max_seeds=3`, `max_neighbors=5`, `max_expanded_hits=4`, `expansion_decay=0.5`).
  - `backend/app/retrieval/hybrid.py` — `HybridRetriever` (`Retriever`, `rrf_k=60`, `vector_weight=1.0`, `keyword_weight=1.0`, `candidate_multiplier=3`).
  - `backend/app/retrieval/__init__.py` — exports Phase 01 + Phase 03 retrieval modules.
- **Phase 03 tests & fixtures**:
  - `backend/tests/fixtures/phase03_retrieval_corpus.py`
  - `backend/tests/unit/{test_keyword_index.py,test_hybrid_retrieval.py}`
- **Mirrored documentation**:
  - `documentation/phases/03-hybrid-retrieval.md` and `documentation/code/backend/...` for all Phase 03 files.

## Decisions and deviations
1. Phase 01: Added `pytorch-cpu` index (`torch==2.15.0` CPU-only), `max_chunk_chars=1500`, and embedder token-length validation.
2. Phase 02: Explicitly declared `networkx>=3.3,<4.0`, preserved `BaselineLineChunker` alongside `SymbolAwareChunker`, single-pass AST call/base extraction in `StaticGraphBuilder`, and graceful empty `GraphResult` for missing/isolated nodes.
3. Phase 03: Implemented pure-Python Okapi BM25 (`k1=1.5`, `b=0.75`, non-negative smoothed IDF) without extra external dependencies; `NoOpReranker` default with optional `LexicalOverlapReranker`; `InvalidInputError` when `filters.symbol_kind` lacks `SymbolStore`; `FileStore` or extension fallback for `filters.language`; pipeline wiring deferred to Phase 04.

## Pending file operations / integration proposals
- Phase 04 will integrate `PythonASTParser`, `SymbolAwareChunker`, `StaticGraphBuilder`, `NetworkXGraphQuery`, `InMemoryBM25KeywordIndex`, and `HybridRetriever` into the analysis pipeline.

## Verification evidence
- **Phase 00 (VERIFIED)**: `38` backend pytest passed, Ruff `0` errors, Mypy `0` errors (`21` files), `3` Vitest passed, TS typecheck & Vite build passed.
- **Phase 01 (VERIFIED)**: `58` backend pytest passed (`7.17s`), Ruff `0` errors, Mypy `0` errors (`30` files), real CPU `BAAI/bge-small-en-v1.5` retrieval smoke check passed; optional live Groq smoke check `NOT RUN`.
- **Phase 02 (VERIFIED)**: `67` backend pytest passed (`2.99s`), Ruff `0` errors, Mypy `0` errors (`34` files).
- **Phase 03 (`2026-11-30`, VERIFIED in `backend/`)**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **76 passed in 3.09s** (0 failed, 0 skipped)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 39 source files**

## Context Required for Next Phase
- **Next eligible phase**: `04` — Integrate static analysis and retrieval ([prompts/04-integrate-analysis.md](prompts/04-integrate-analysis.md)). Recommend committing Phase 03 before starting Phase 04.
- **Shared documents**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md}`, `prompts/04-integrate-analysis.md`.
- **Actual source & contracts**: `backend/app/contracts/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `backend/app/retrieval/*`, `backend/app/storage/memory.py`, `backend/app/services/vertical_slice.py`.
- **Tests & fixtures**: `backend/tests/fixtures/*`, `backend/tests/unit/*`, `backend/tests/integration/*`.
- **Blockers / pending**: None.
