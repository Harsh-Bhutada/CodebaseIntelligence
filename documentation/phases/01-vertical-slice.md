# Phase 01 — Local Ingestion to Baseline RAG

**Status:** `VERIFIED`  
**Baseline:** Phase 00 commit `55830cbb570c2e1cb6abe2e51482a9a0f63b9d70` (ready for Phase 01 commit)

## 1. Summary of Changes & Approved Decisions
- **Dependencies (`backend/pyproject.toml`, `backend/uv.lock`)**:
  - Added `chromadb==1.5.9`, `sentence-transformers==5.7.0`, and `groq==1.7.0` via `uv lock` and `uv sync --extra dev` in `backend/.venv` (Python `3.12.16`).
  - Configured `[tool.uv.index]` (`pytorch-cpu` at `https://download.pytorch.org/whl/cpu`) and `[tool.uv.sources]` so CPU-only `torch==2.15.0` installed cleanly on Windows without CUDA GPU packages.
- **Ingestion & Chunking**:
  - `backend/app/ingestion/local.py`: `LocalRepositoryReader` (`RepositoryReader`) enforcing approved local roots, rejecting `..` traversal/symlinks, excluding `.git`, `node_modules`, `.venv`, `__pycache__`, `.env*`, key/secret patterns, and binary null-byte files, normalizing CRLF -> LF, hashing via SHA-256, and enforcing `max_files`, `max_file_bytes`, and `max_total_bytes` (`BudgetExceededError`). Default `allowed_extensions = (".py",)`.
  - `backend/app/parsing/chunker.py`: `BaselineLineChunker` (`Chunker`) with `chunk_lines=80`, `overlap_lines=20`, `max_chunk_chars=1500`, 1-based inclusive spans, empty files returning `[]`, no redundant trailing chunks, and oversized single-line splitting to avoid silent embedder truncation.
- **Embeddings, Vector Index & Temporary Storage**:
  - `backend/app/retrieval/embedder.py`: `LocalSentenceTransformerEmbedder` (`Embedder`) targeting local CPU (`BAAI/bge-small-en-v1.5`), validating actual model dimension (`384`) at initialization and checking token limits (`max_input_tokens=512`) instead of silently truncating.
  - `backend/app/retrieval/vector_index.py`: `ChromaVectorIndex` (`VectorIndex`) enforcing strict `snapshot_id` filtering, `EmbeddingConfigMetadata` compatibility validation (incompatible config requires reindexing), and `delete_snapshot`.
  - `backend/app/storage/memory.py`: Temporary in-memory implementations (`InMemoryRepositoryStore`, `InMemorySnapshotStore`, `InMemoryFileStore`, `InMemoryChunkStore`, `InMemoryStorageBundle`) for Phase 01 until Phase 05 PostgreSQL persistence.
- **LLM Provider, Baseline RAG & CLI**:
  - `backend/app/llm/groq_provider.py`: `GroqLLMProvider` (`LLMProvider`) defaulting to `openai/gpt-oss-120b`, enforcing explicit consent (`allow_external_llm`) and non-empty `GROQ_API_KEY`, disabling parallel/hosted provider tools, scrubbing secrets, and mapping rate limits/timeouts to `BudgetExceededError`/`ProviderUnavailableError`.
  - `backend/app/intelligence/baseline_rag.py`: `BaselineRAGOrchestrator` (`Orchestrator`) verifying `SnapshotStatus.READY` and repository `allow_external_llm`, wrapping snippets as untrusted data, validating every citation (`chunk_id` + 1-based line bounds), dropping fabricated citations, and abstaining when evidence is missing or invalid.
  - `backend/app/services/vertical_slice.py` & `demo_cli.py`: `VerticalSliceService` and minimal CLI entrypoint (`python -m app.services.demo_cli`).

## 2. Verification Report

### Automated Offline Verification (Fake Embedder & Fake LLMProvider, Isolated Chroma)
- **Working Directory**: `c:\Users\nitin\Projects\CodebaseIntelligence\backend`
- **Initial Failure & Fixes Applied**:
  - `test_rejects_unapproved_roots_traversal_and_wrong_source_kind` failed because `RepoInput` already rejects `".."` with `pydantic.ValidationError` prior to `LocalRepositoryReader.read()`; updated test to verify both `ValidationError` on `RepoInput` and `InvalidInputError` via `RepoInput.model_construct(...)`.
  - Fixed 4 Ruff warnings (`E501` line length in `local.py`/`baseline_rag.py`, `N818` `_RateLimitError` in `test_groq_provider.py`, redundant `.encode("utf-8")` in fixture `auth.py`).
- **Passing Final Commands**:
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **58 passed in 7.17s** (0 failed, 0 skipped) (**PASS**)
  - `.venv\Scripts\ruff.exe check app tests` -> **All checks passed!** (0 errors) (**PASS**)
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 30 source files** (**PASS**)

### Manual / Real-Model Smoke Verification
- **Real CPU `BAAI/bge-small-en-v1.5` Embedding + Chroma Retrieval (`PASS`)**:
  - Command: `.venv\Scripts\python.exe -m app.services.demo_cli --root tests/fixtures --repo sample_python_repo --question "Where are session tokens verified?"`
  - Observed result: Model loaded on CPU, `384` dimension validated, `"mode": "offline_retrieval_only"`, top hit `app/auth.py` (`1..18`, score `0.7715`), followed by `app/__init__.py` (`0.6023`) and `app/billing.py` (`0.5228`).
  - Minor note: `sentence-transformers` 5.7.0 emits a `FutureWarning` noting `get_sentence_embedding_dimension` was renamed to `get_embedding_dimension` (non-blocking; can be updated alongside Phase 03/04 if desired).
- **Optional Opt-In Live Groq Check (`NOT RUN`)**:
  - Not executed (external LLM access remains disabled by default `ALLOW_EXTERNAL_LLM=false`; Groq live availability and account limits will be verified when opt-in integration testing is run).

## 3. Known Limitations (Phase 01 Boundary)
- Line-based chunking only (no Python AST symbols, imports, or dependency/call graph yet — Phase 02).
- Vector-only retrieval (no BM25 keyword fusion or reranking yet — Phase 03).
- In-memory metadata storage (`InMemoryStorageBundle`) does not persist across process restarts (Phase 05).
- No HTTP endpoints for repositories/search/chat yet (Phase 08).

## 4. Context Required for Next Phase (Phases 02 & 03)
- **Next eligible phases**: `02` (Python AST, symbols and graph) and `03` (Hybrid search and ranking). Recommend creating a Phase 01 Git commit before branching or executing Phases 02/03.
- **Shared docs**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `documentation/phases/00-foundation.md`, `documentation/phases/01-vertical-slice.md`, `prompts/02-static-analysis.md`, `prompts/03-hybrid-retrieval.md`.
- **Actual source & contracts**: `backend/app/contracts/{models.py,protocols.py,__init__.py}`, `backend/app/core/{config.py,errors.py}`, `backend/app/ingestion/local.py`, `backend/app/parsing/chunker.py`, `backend/app/retrieval/{embedder.py,vector_index.py}`, `backend/app/storage/memory.py`, `backend/app/llm/groq_provider.py`, `backend/app/intelligence/baseline_rag.py`, `backend/app/services/vertical_slice.py`.
- **Tests & fixtures**: `backend/tests/fixtures/sample_python_repo/`, `backend/tests/unit/{test_local_ingestion.py,test_baseline_chunker.py,test_vector_retrieval.py,test_groq_provider.py,test_baseline_rag.py}`, `backend/tests/integration/test_vertical_slice.py`.
- **Blockers**: None for Phases 02 and 03.
