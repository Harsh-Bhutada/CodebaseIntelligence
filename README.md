# Codebase Intelligence Platform

Evidence-backed local codebase analysis, dependency & call graphing, hybrid vector + BM25 search, bounded tool-calling Q&A, and verified Markdown architecture reporting.

---

## Overview & Capabilities
Developers unfamiliar with a Python repository can submit an approved local directory or public HTTPS GitHub URL and inspect:
- **Repository & Snapshot Lifecycle:** Background ingestion, reindexing with isolated historical snapshots, startup recovery, and atomic deletion.
- **Code Explorer:** Sorted directory tree, read-only line-numbered source viewer with exact `[start_line..end_line]` highlighting, and Python AST symbol outline.
- **Dependency & Call Graph:** Bounded React Flow subgraph (`file`, `module`, `symbol`), `imports`/`defines`/`calls`/`inherits` edge inspection, and conservative unresolved reference tracking.
- **Hybrid Code Search:** Dense local embeddings (`BAAI/bge-small-en-v1.5`) + BM25 lexical search combined via Reciprocal Rank Fusion (RRF), heuristic reranking, and bounded graph expansion.
- **Grounded Q&A & Verified Reports:** Optional, consent-gated external LLM tool orchestration (`ToolCallingOrchestrator`) and bottom-up hierarchical Markdown report export (`HierarchicalSummaryService`) with strict observed-span citation checking and safe Markdown rendering.

---

## High-Level Architecture
- **Frontend:** React 19 + TypeScript + Vite (`frontend/`) with `HttpCodeIntelApiClient` (default) and explicit offline `MockCodeIntelApiClient`.
- **Backend API:** FastAPI modular monolith (`backend/app/main.py`) exposing 15 frozen `/api/v1` endpoints (`repositories`, `jobs`, `snapshots`, `health`) using single-worker execution (`--workers 1`) and a bounded background worker pool.
- **Authoritative Storage:** Native PostgreSQL 16 + SQLAlchemy 2 + Psycopg 3 + Alembic (`codeintel_dev` for dev, separate `codeintel_test` for integration tests).
- **Derived Indexes:** Persistent local Chroma vector index + per-snapshot in-memory BM25 lazily rebuilt from PostgreSQL chunks on cache miss or restart.
- **External LLM Adapter:** Consent-gated Groq adapter (`allow_external_llm=False` globally and per repository by default).

---

## Repository Structure
```text
CodebaseIntelligence/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI lifespan dependencies, health probe, frozen DTO schemas, /api/v1 routes
│   │   ├── contracts/      # Frozen domain models & protocols
│   │   ├── core/           # Config settings, sanitized error envelopes, structured logging
│   │   ├── graph/          # NetworkX static dependency & call graph builder/queries
│   │   ├── ingestion/      # Local & public GitHub HTTPS ZIP repository readers
│   │   ├── intelligence/   # Tool orchestrator, budgets, prompts, summarizer, reporter, baseline RAG
│   │   ├── llm/            # Consent-gated Groq provider adapter
│   │   ├── parsing/        # Python AST parser & symbol-aware chunker
│   │   ├── retrieval/      # CPU embedder, Chroma vector index, BM25, RRF, reranker, graph expander
│   │   ├── services/       # IntegratedAnalysisEngine, PostgresAnalysisService, SnapshotAwareRetriever
│   │   └── storage/        # SQLAlchemy ORM schema, database helpers, PostgreSQL & memory stores
│   ├── migrations/         # Alembic schema migrations
│   └── tests/              # Unit tests & real PostgreSQL integration suites
├── frontend/
│   ├── src/
│   │   ├── api/            # CodeIntelApiClient, HttpCodeIntelApiClient, explicit MockCodeIntelApiClient
│   │   ├── features/       # Repositories, Overview, Code Explorer, Graph, Search, Chat, Report panels
│   │   ├── hooks/          # Bounded background job poller (useJobPoller)
│   │   ├── types/          # Frozen TypeScript API DTO mirrors
│   │   └── utils/          # File tree builder & hardened SafeMarkdown renderer
│   └── tests/              # Vitest & React Testing Library component/contract tests
└── documentation/          # Phase completion reports & 1:1 mirrored code documentation
```

---

## Windows Local Setup & Prerequisites
- **Git**, **Python 3.12** (`>=3.12,<3.13`), **`uv`**, **Node.js LTS + npm**, and **Native PostgreSQL 16** running on `127.0.0.1:5432` (Docker / WSL 2 are **not** required; optional `compose.yaml` is kept as an alternative).
- Create separate least-privilege roles and databases in PostgreSQL:
  - Development role `codeintel_app` owning database `codeintel_dev` (`DATABASE_URL`)
  - Integration-test role `codeintel_test_app` owning database `codeintel_test` (`TEST_DATABASE_URL`)
  - Never use the `postgres` superuser for application execution or tests.

### 1. Backend Installation & Database Migration
```powershell
cd backend
uv python install 3.12
uv venv --python 3.12 .venv
uv sync --extra dev

# Configure backend/.env from template (never commit backend/.env or real secrets):
Copy-Item .env.example .env
# Edit backend/.env with your local DATABASE_URL, TEST_DATABASE_URL, and narrow ALLOWED_LOCAL_ROOTS
# Example: ALLOWED_LOCAL_ROOTS=./tests/fixtures

# Apply migrations to dev and test databases:
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\alembic.exe -x db_env=test upgrade head
```

### 2. Frontend Installation & Configuration
```powershell
cd frontend
npm install

# Optional: inspect frontend/.env.example (Live HTTP mode via Vite /api proxy is default;
# set VITE_USE_MOCK_API=true only for offline mock UI walkthroughs).
```
All `VITE_*` variables are public in client bundles—never place Groq API keys or PostgreSQL credentials in frontend configuration.

---

## Starting the Full-Stack Application (Loopback Only)

1. **Terminal 1 — Start FastAPI Backend (`127.0.0.1:8000`, single worker):**
   ```powershell
   cd backend
   .venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
   - Health endpoint: `http://127.0.0.1:8000/api/v1/health`
   - Swagger UI: `http://127.0.0.1:8000/api/v1/docs`

2. **Terminal 2 — Start Vite React Frontend (`127.0.0.1:5173`, Live HTTP Mode):**
   ```powershell
   cd frontend
   npm run dev
   ```
   Open `http://127.0.0.1:5173`. By default, `HttpCodeIntelApiClient` sends relative `/api/v1/...` requests through Vite's dev proxy (`frontend/vite.config.ts`) to `http://127.0.0.1:8000`. Optionally set `VITE_API_BASE_URL=http://127.0.0.1:8000` for direct CORS requests.

3. **Shutting Down:** Press `Ctrl+C` in both terminals. FastAPI lifespan drains active background job workers cleanly before disposing the PostgreSQL connection pool.

4. **Optional Offline Mock Mode:** To run the frontend UI standalone without FastAPI:
   ```powershell
   cd frontend
   $env:VITE_USE_MOCK_API="true"; npm run dev
   ```

---

## Security & External LLM Consent
- **Local Roots (`ALLOWED_LOCAL_ROOTS`):** Set `ALLOWED_LOCAL_ROOTS` to specific workspace parent folders (never `/` or `C:\`). Local secret files (`.env*`, keys, certificates) are excluded automatically.
- **External LLM Off by Default:** Static analysis, explorer, graph, and hybrid vector+BM25 search work 100% locally without a `GROQ_API_KEY`. Chat Q&A and Markdown report generation require both global server opt-in (`ALLOW_EXTERNAL_LLM=true` + `GROQ_API_KEY` in `backend/.env`) and explicit per-repository consent checked in the submission modal.

---

## Running Verification Suites

### Backend (`backend/`)
```powershell
.venv\Scripts\ruff.exe check app tests migrations
.venv\Scripts\mypy.exe app
.venv\Scripts\python.exe -m pytest tests -v
```

### Frontend (`frontend/`)
```powershell
npm run typecheck
npx vitest run
npm run build
```

---

## Troubleshooting & Current Limitations
- **Database Unavailable (`503 provider_unavailable`):** Confirm PostgreSQL 16 is listening on `127.0.0.1:5432` and `.venv\Scripts\alembic.exe upgrade head` has been executed against `codeintel_dev`.
- **First-Run Embedding Model Download:** `BAAI/bge-small-en-v1.5` (~130 MB) downloads automatically on the first analysis/startup when not already cached locally in HuggingFace cache.
- **Local Path Validation Errors:** Ensure your submitted repository directory sits inside a folder listed in `ALLOWED_LOCAL_ROOTS` in `backend/.env`.
- **Single-User Scope:** Designed for single-process loopback local operation (`--workers 1`); multi-tenant auth and distributed workers are out of scope. Python is the primary AST-parsed language; runtime dynamic dispatch and external calls appear under unresolved references.
