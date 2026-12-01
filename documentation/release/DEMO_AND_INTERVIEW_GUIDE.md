# Codebase Intelligence Platform — Demo & Technical Interview Guide

## 1. Two-Minute Architecture Elevator Pitch
Codebase Intelligence Platform is an evidence-backed repository exploration, static dependency & call graph, hybrid code search, and consent-gated AI Q&A / architecture report platform built as a **single-worker FastAPI + React/TypeScript modular monolith** over **native PostgreSQL 16** and **local ChromaDB + lazy BM25**:
- **Deterministic core without mandatory external LLM:** Repository ingestion (`LocalRepositoryReader`, `GitHubRepositoryReader`), Python AST symbol extraction (`PythonASTParser`, `SymbolAwareChunker`), conservative static call/import/inheritance graphs (`StaticGraphBuilder`, `NetworkXGraphQuery`), and CPU-local hybrid retrieval (`BAAI/bge-small-en-v1.5` + Okapi BM25 fused via RRF + `LexicalOverlapReranker` + bounded `GraphContextExpander`) run 100% locally.
- **Zero-trust AI grounding:** Both Q&A (`ToolCallingOrchestrator`) and hierarchical bottom-up architecture reporting (`HierarchicalSummaryService`) fail closed (`allow_external_llm=False` globally and per repository), sanitize untrusted source text inside escaped XML blocks, enforce token/call budgets, and strip any citation whose `chunk_id` or `[start_line, end_line]` span was never shown verbatim to the model (`ObservedSpanTracker`).

---

## 2. End-to-End Request & Data Flow
1. **Submission (`POST /api/v1/repositories`):** Validates `RepoInput` (`LOCAL` approved root or `https://github.com/<owner>/<repo>`), creates `Repository` and `STAGING` `Snapshot`, enqueues a `Job` (`202 Accepted`), and runs background stages (`validating -> fetching -> parsing -> graphing -> embedding -> finalizing`).
2. **Authoritative Persistence vs Derived Indexes:**
   - **Source of truth (`PostgreSQL 16`):** Repositories, snapshots, jobs (`JobRow.repo_id` uses `ON DELETE SET NULL` so delete jobs stay pollable after repo removal), normalized `SourceFile`s, AST `Symbol`s, graph nodes/edges/unresolved references, chunks, hierarchical summaries (`model@prompt_version` cache key), and Markdown reports.
   - **Derived indexes:** Persistent local `ChromaVectorIndex` (embedding model + dimension validated on upsert/query) and in-memory `InMemoryBM25KeywordIndex` wrapped by `SnapshotAwareRetriever`, which lazily rebuilds missing snapshot BM25 state directly from PostgreSQL `Chunk`s after restarts.
3. **Interactive Querying (`/api/v1/snapshots/{id}/...`):**
   - File tree & `[start_line..end_line]` highlighted viewer (`/files`, `/files/{file_id}`)
   - AST symbol list (`/symbols`)
   - Bounded graph queries filtered by `node_kind`, `edge_kind`, `depth`, and `limit` (`/graph`)
   - Hybrid search with RRF, reranking, and bounded graph neighbor expansion (`/search`)
   - Consent-gated Q&A (`/qa`) and background report generation (`/report`) rendered safely via `SafeMarkdown` (`skipHtml`, sanitized URLs, no remote image fetching).

---

## 3. Reproducible Live Demo Walkthrough (5–10 Minutes)

### Pre-Flight (Local Windows Setup)
1. Ensure PostgreSQL 16 is running and Alembic migrations are at `head` for both `codeintel_dev` and `codeintel_test`.
2. Ensure `backend/.env` sets narrow `ALLOWED_LOCAL_ROOTS=./tests/fixtures` and keep `ALLOW_EXTERNAL_LLM=false` unless explicitly demonstrating live Groq Q&A.
3. Terminal 1 (`backend/`):
   ```powershell
   .venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
4. Terminal 2 (`frontend/`):
   ```powershell
   npm run dev
   ```
5. Open `http://127.0.0.1:5173`.

### Live Walkthrough Script
1. **Health & Live HTTP Mode:** Point out the header badge (`Live HTTP Mode`) and health probe (`status: ok`, `database: ready`, `vector_store: ready`, `llm_provider: not_configured`). Explain why `Mock API Mode` is explicit-only rather than a silent fallback.
2. **Submit Local Repository:** Open `Submit Repository`, pick a disposable copy of `tests/fixtures/phase02_python_repo`, note external LLM consent is **unchecked by default**, submit, and narrate real job polling (`queued -> running -> succeeded`).
3. **Overview & Code Explorer:** Inspect file/symbol/chunk/unresolved counts (`Architecture Report: NONE`), browse `pkg/core/auth_service.py`, jump to symbol lines (`AuthService.authenticate`), and verify line-exact source highlighting.
4. **Dependency & Call Graph:** Filter to `symbol` nodes or open `hmac.new` -> click `View Line 14` (highlighting the unresolved reference directly in code) to demonstrate conservative static graphing (no false call edges on dynamic bindings).
5. **Hybrid Search:** Search `"authenticate"` with `language=python`, explain RRF + `LexicalOverlapReranker` + 1-hop graph expansion, and click `Open in Viewer`.
6. **Consent Guard / Fallback Demo (No-LLM Path):** Navigate to **Chat** or **Report** with `ALLOW_EXTERNAL_LLM=false`. Attempt a query or report generation -> point out the clean sanitized `provider_unavailable` / consent error with zero fabricated answer. *(Optionally enable external consent + `GROQ_API_KEY` only on non-sensitive code to demonstrate cited Q&A.)*
7. **Reindex & Persistence Across Restart:** Add a small file to the disposable repo copy -> trigger **Reindex** -> confirm a distinct second snapshot ID while historical snapshots stay isolated -> press `Ctrl+C` on Uvicorn and restart it -> run Hybrid Search again to demonstrate PostgreSQL persistence + lazy BM25 index rebuild.
8. **Clean Deletion:** Delete the repository with modal confirmation, highlighting `JobStatusDTO.repo_id = null` handling so the job banner settles cleanly without errors.

---

## 4. Deep Technical Interview Questions & Defensible Answers

1. **Why a modular monolith with `--workers 1` instead of microservices + Celery/Redis?**
   - Our primary bottlenecks are local SQLite/Chroma locks, single-node CPU embeddings (`BAAI/bge-small-en-v1.5`), and developer setup simplicity on Windows without mandatory Docker/Redis. Protocols in `app/contracts/protocols.py` (`RepositoryReader`, `Parser`, `Chunker`, `GraphBuilder`, `Embedder`, `VectorIndex`, `KeywordIndex`, `Retriever`, `Orchestrator`, `LLMProvider`) keep clean seams so distributed workers can swap in behind `AnalysisService` later without rewriting business logic.

2. **Why `JobRow.repo_id` nullable with `ON DELETE SET NULL`?**
   - Deleting a repository removes all cascade-owned snapshots, files, symbols, chunks, and derived Chroma/BM25 data. Keeping the delete `Job` row queryable after `DELETE /repositories/{id}` (`202 Accepted`) requires retaining the job with `repo_id=None` once the `RepositoryRow` is deleted, which also cleanly surfaces completion to `useJobPoller` on the frontend.

3. **Why separate Track A (Retrieval) from Track B (Answer Generation) in evaluation?**
   - Vector search, BM25, and RRF rank code spans (`Recall@K`, `MRR`, latency); RAG orchestrators consume those spans plus tool calls and LLMs to produce grounded claims and abstentions. Conflating them hides whether failures come from poor candidate recall versus prompt/tool orchestration or overconfident synthesis.

4. **Why canonical source-span matching instead of chunk IDs across chunkers?**
   - Line-window chunking (`BaselineLineChunker`) and AST chunking (`SymbolAwareChunker`) assign completely different chunk UUIDs and boundaries to the exact same function. Checking deduplicated `[start_line, end_line]` interval overlap per `(file, expected_span)` keeps comparison fair and prevents multiple overlapping hits on one function from inflating `Recall@K > 1.0`.

5. **How do you guarantee citations aren't fabricated by the LLM?**
   - `ObservedSpanTracker` records the exact clamped `[shown_start_line, shown_end_line]` ranges returned to the model via `search_code` / `get_file`. At synthesis time, `ToolCallingOrchestrator` rejects any citation pointing to an unseen `chunk_id` or outside observed lines, forcing `insufficient_evidence=True` when all citations are stripped.

6. **How is prompt injection inside analyzed repositories mitigated?**
   - System prompts treat repository content strictly as untrusted data; evidence payloads escape closing XML delimiters via `escape_untrusted_text()`; tool inputs/arguments use strict Pydantic `extra="forbid"` schemas with allowlisted read-only tools only; chat history trims bounds safely; and frontend `SafeMarkdown` sets `skipHtml`, drops `rehype-raw`, and blocks unsafe URL schemes (`javascript:`, `data:`) and remote image requests.

7. **How does the static graph stay honest on dynamic Python code?**
   - `StaticGraphBuilder` resolves lexical scopes, same-file `self.`/`cls.` bindings, and unambiguous imports conservatively. Unknown, external, or dynamic expressions emit `UnresolvedReference` records with evidence lines rather than guessing false edges.

8. **How do reindexing failures avoid corrupting active state?**
   - New snapshots are created in `STAGING`. Parsing, chunking, graphing, PostgreSQL writes, and Chroma/BM25 upserts run before flipping `SnapshotStatus.READY` and updating `Repository.active_snapshot_id`. Failed runs run compensating Chroma/BM25 cleanup and preserve the previous `READY` snapshot intact.

---

## 5. Portfolio Framing & Honest Limitations
- **Strengths:** Strict contract boundaries (Pydantic + SQLAlchemy + React TS), reproducible Track A & Track B benchmarks separating deterministic regression from `BAAI/bge-small-en-v1.5` embeddings, behavioral security tests against traversal/zip-slip/secret leakage/prompt injection, and Windows-native setup without container lock-in.
- **Known Scope Boundaries & Limitations:**
  - Static AST/graph extraction targets **Python** modules (`SyntaxError` files fall back gracefully to line chunking with recorded diagnostics; non-Python files index lexically/semantically without AST symbols).
  - BM25 state is stored in memory per process (`--workers 1`) and rebuilt lazily from PostgreSQL on first post-restart query (`SnapshotAwareRetriever`).
  - Live external LLM generation (`--mode live-llm`) is consent-gated and requires explicit `ALLOW_EXTERNAL_LLM=true` + `GROQ_API_KEY`; default automated CI/test runs verify deterministic/CPU evaluation without consuming external LLM quota.
