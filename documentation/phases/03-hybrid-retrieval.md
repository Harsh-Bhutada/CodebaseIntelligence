# Phase 03 — Hybrid Search and Ranking

**Status:** `VERIFIED`  
**Baseline:** Phase 02 commit `4258bbf` (ready for Phase 03 commit)

## 1. Summary of Changes & Approved Decisions
- **Code-Aware Tokenizer (`backend/app/retrieval/tokenizer.py`)**:
  - `tokenize_code` and `tokenize_chunk_document` preserve full identifiers while splitting `snake_case`, `camelCase`, `PascalCase`, and letter-digit boundaries without lossy stemming.
- **In-Process Okapi BM25 (`backend/app/retrieval/keyword_index.py`)**:
  - `InMemoryBM25KeywordIndex` (`KeywordIndex` protocol) with `k1=1.5`, `b=0.75`, non-negative smoothed IDF $\ln(1 + (N - df + 0.5)/(df + 0.5))$, precomputed postings/`avgdl`/`idf`, zero-relevance exclusion, strict snapshot isolation, and deterministic tie-breaking. Zero external BM25 dependencies added.
- **Optional Bounded Reranker (`backend/app/retrieval/reranker.py`)**:
  - `Reranker` protocol with `NoOpReranker` (default) and `LexicalOverlapReranker` (`max_candidates=30`, deterministic). No external cross-encoder models or APIs.
- **Bounded Graph Expansion (`backend/app/retrieval/graph_expander.py`)**:
  - `GraphContextExpander` reusing Phase 02 `GraphQuery` + `ChunkStore` (`depth=1`, `max_seeds=3`, `max_neighbors=5`, `max_expanded_hits=4`, `expansion_decay=0.5`), capping expanded scores below strong direct hits, enforcing `SearchFilters`, preventing cycles/duplicates, and degrading gracefully on `NotFoundError`.
- **Hybrid Retriever (`backend/app/retrieval/hybrid.py`)**:
  - `HybridRetriever` (`Retriever` protocol) implementing RRF (`rrf_k=60`, `vector_weight=1.0`, `keyword_weight=1.0`, `candidate_multiplier=3`), early snapshot and `SearchFilters` enforcement (`InvalidInputError` when `symbol_kind` lacks `SymbolStore`; `FileStore` or recognized-extension fallback for `language`), span/hash deduplication, and deterministic sorting.
- **Deferred Wiring**:
  - `VerticalSliceService` and Phase 01 pipeline left untouched; full Phase 02 + Phase 03 integration belongs to Phase 04.

## 2. Verification Report

### Automated Verification (`2026-11-30`)
- **Working Directory**: `c:\Users\nitin\Projects\CodebaseIntelligence\backend`
- **Initial Failures & Fixes Applied**:
  - Fixed `_SUBTOKEN_PATTERN` lookahead in `app/retrieval/tokenizer.py` (`(?=[A-Z][a-z]|$|[0-9])`) so `HTTP2Client` cleanly tokenizes to `['http2client', 'http', '2', 'client']`.
  - Updated `test_hybrid_retrieval.py` stub chunks to use distinct `file_id`s (avoiding span-dedup collapse on shared `(fid, 1, 2)`), decoupled `docs/architecture.md` semantic dim in `phase03_retrieval_corpus.py`, tested `GraphContextExpander` cleanly with `keyword_index` + `NetworkXGraphQuery`, and wrapped long line in `phase03_retrieval_corpus.py:206`.
- **Passing Final Commands**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **76 passed in 3.09s** (0 failed, 0 skipped; covers all 67 Phase 00–02 regression tests plus 9 Phase 03 tokenization, BM25, RRF, filter, reranker, graph expansion, isolation, and synthetic benchmark tests) (**PASS**)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors) (**PASS**)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 39 source files** (**PASS**)

### Manual Checks
- `[x]` Confirmed `VerticalSliceService`, `app/contracts/`, `app/parsing/`, and `app/graph/` remain untouched.

## 3. Known Limitations (Phase 03 Boundary)
- Candidate-pool truncation (`max_candidates=100`) occurs before post-filtering; highly selective filters may return fewer than `limit` hits until SQL-backed filtering is added in Phase 05+.
- `InMemoryBM25KeywordIndex` stores postings in memory per process.
- Baseline-vs-hybrid comparison on the synthetic Phase 03 fixture is a deterministic sanity check, not a replacement for Phase 10 evaluation.

## 4. Context Required for Next Phase (Phase 04 — Integrate Static Analysis and Retrieval)
- **Next eligible phase**: `04` (Integrate static analysis and retrieval). Recommend creating a Phase 03 Git commit before starting Phase 04.
- **Shared docs**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md,03-hybrid-retrieval.md}`, `prompts/04-integrate-analysis.md`.
- **Actual source**: `backend/app/contracts/*`, `backend/app/parsing/*`, `backend/app/graph/*`, `backend/app/retrieval/*`, `backend/app/storage/memory.py`, `backend/app/services/vertical_slice.py`.
- **Tests & fixtures**: `backend/tests/fixtures/*`, `backend/tests/unit/*`, `backend/tests/integration/*`.
- **Blockers**: None for Phase 04.
