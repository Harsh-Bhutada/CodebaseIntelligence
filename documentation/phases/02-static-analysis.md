# Phase 02 — Python AST, Symbols and Graph Analysis

**Status:** `VERIFIED`  
**Baseline:** Phase 01 commit `4c7de7e` (ready for Phase 02 commit)

## 1. Summary of Changes & Approved Decisions
- **Dependencies (`backend/pyproject.toml`, `backend/uv.lock`)**:
  - Declared `"networkx>=3.3,<4.0"` explicitly (resolved at `networkx==3.7`) via `uv lock` and `uv sync --extra dev` on Python `3.12.16`.
  - Added `[[tool.mypy.overrides]]` for `networkx` / `networkx.*` (`ignore_missing_imports = true`) while retaining `strict = true` for all `app` modules.
- **Parsing & Symbol-Aware Chunking (`backend/app/parsing/`)**:
  - Kept `BaselineLineChunker` intact in `backend/app/parsing/chunker.py` (preserving Phase 01 functionality and Phase 10 evaluation baseline).
  - Created `backend/app/parsing/ast_parser.py` (`PythonASTParser` implementing `Parser`): extracts nested `CLASS`, `FUNCTION`, `ASYNC_FUNCTION`, `METHOD`, and `ASYNC_METHOD` symbols with `parent_id`, decorator-inclusive 1-based inclusive line spans, dot-preserving `ImportRef`s, and per-file `ParseDiagnostic`s on syntax errors or non-Python inputs without executing repository code.
  - Created `backend/app/parsing/symbol_chunker.py` (`SymbolAwareChunker` implementing `Chunker`): aligns chunks to AST symbols, splits oversized classes by methods + header and oversized functions within `max_chunk_chars=1500`/`max_chunk_lines=80`, covers uncovered top-level spans (`symbol_id=None`), and falls back deterministically to `BaselineLineChunker` for malformed/non-Python/symbol-less files. Production pipeline wiring deferred to Phase 04.
- **Static Graph & NetworkX Query (`backend/app/graph/`)**:
  - Created `backend/app/graph/builder.py` (`StaticGraphBuilder` implementing `GraphBuilder`): builds repository module map supporting both flat root and `src/`-layout heuristic (when `src/__init__.py` is absent), detects duplicate/ambiguous module names without silent overwrites, parses each valid Python file once to extract class bases (`INHERITS`) and conservative direct `CALLS` (`confidence=0.85`–`1.0`) alongside `DEFINES` and `IMPORTS`, and records external/ambiguous/dynamic references explicitly in `UnresolvedReference`.
  - Created `backend/app/graph/query.py` (`NetworkXGraphQuery` implementing `GraphQuery`): backed by `networkx.MultiDiGraph`, enforcing `NotFoundError` for unknown `snapshot_id`, `InvalidInputError` for invalid `depth`/`limit`, empty `GraphResult` for absent `node_id` or isolated `get_neighbors` queries, and cycle-safe deterministic bounded BFS.

## 2. Verification Report

### Automated Verification (`2026-11-30`)
- **Working Directory**: `c:\Users\nitin\Projects\CodebaseIntelligence\backend`
- **Initial Failure & Fixes Applied**:
  - `mypy app` initially reported missing stubs for `networkx` (`import-untyped`) and `list[str]` passed to `allowed_edge_endpoints: set[str]` in `app/graph/query.py:112`; fixed via `set(visited_ids)` in `query.py` and `[[tool.mypy.overrides]]` for `networkx.*` in `pyproject.toml`.
- **Passing Final Commands**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **67 passed in 2.99s** (0 failed, 0 skipped; covers all 58 Phase 00/01 regression tests plus 9 Phase 02 AST/chunker/graph unit tests) (**PASS**)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors) (**PASS**)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 34 source files** (**PASS**)

### Manual Checks
- `[x]` Verified `StaticGraphBuilder` and `PythonASTParser` do not import or execute analyzed fixture code and leave `app/contracts/` untouched.

## 3. Known Limitations (Phase 02 Boundary)
- `StaticGraphBuilder` parses `SourceFile.content` once per file to extract call sites and bases without altering the frozen `ParseResult` contract (documented trade-off; internal AST caching can be added if profiling warrants).
- Dynamic dispatch (`handlers[key]()`, `getattr`), cross-file duck-typed method calls, and `importlib` dynamic imports are intentionally emitted as `UnresolvedReference` rather than guessed.
- `SymbolAwareChunker` and graph modules are not wired into `VerticalSliceService` until Phase 04.

## 4. Context Required for Next Phase (Phase 03 — Hybrid Search and Ranking)
- **Next eligible phase**: `03` (Hybrid search and ranking). Recommend creating a Phase 02 Git commit before starting Phase 03.
- **Shared docs**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/{00-foundation.md,01-vertical-slice.md,02-static-analysis.md}`, `prompts/03-hybrid-retrieval.md`.
- **Actual source & contracts**: `backend/app/contracts/*`, `backend/app/core/*`, `backend/app/retrieval/{embedder.py,vector_index.py}`, `backend/app/parsing/{ast_parser.py,chunker.py,symbol_chunker.py}`, `backend/app/graph/{builder.py,query.py}`.
- **Tests & fixtures**: `backend/tests/fixtures/{sample_python_repo,phase02_python_repo}/`, `backend/tests/unit/*`, `backend/tests/integration/*`.
- **Blockers**: None for Phase 03.
