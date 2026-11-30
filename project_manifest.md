# Project manifest — actual state
Status: PHASE 00 VERIFIED. Foundation scaffold, frozen contracts, SQLAlchemy schema specification, `/api/v1/health` API shell, React/Vite/TypeScript shell, offline test suites, and mirrored documentation are verified. Phase 01 is now eligible to begin after recording a Phase 00 baseline Git commit.

## Update after each phase
Record date/commit, phase status, actual file tree delta, implemented module responsibilities, public signatures and DTOs, schema/migration versions, dependency versions, configuration names (never values), decisions and deviations, integration status, tests executed and results, manual verification, known limitations and next eligible phase. Parallel tasks submit deltas to integrator rather than editing this file concurrently. Remove stale statements; retain decision history. Never mark a planned feature implemented or a test passed without evidence.

## Current baseline
- Date: 2026-11-30
- Git root: Local Git repository initialized at `C:/Users/nitin/Projects/CodebaseIntelligence` (`git rev-parse --show-toplevel` verified); ready for Phase 00 baseline commit (`git add` + `git commit`).
- Python environment: Python `3.12.16` installed via `uv`, virtual environment at `backend/.venv` (`requires-python = ">=3.12,<3.13"`), global Python `3.13.1` untouched.
- Node environment: Node `v25.9.0`, npm `11.1.0`, dependencies installed in `frontend/node_modules`.

## Phase status register
| Phase | Status | Evidence / report |
|---|---|---|
| 00 | VERIFIED | [00-foundation.md](documentation/phases/00-foundation.md) — 38 backend pytest passed, Ruff clean, Mypy clean (21 files), 3 Vitest passed, TS typecheck & Vite build passed |
| 01 | NOT STARTED | Eligible to start (depends on Phase 00) |
| 02 | NOT STARTED | None |
| 03 | NOT STARTED | None |
| 04 | NOT STARTED | None |
| 05 | NOT STARTED | None |
| 06 | NOT STARTED | None |
| 07 | NOT STARTED | None |
| 08 | NOT STARTED | None |
| 09 | NOT STARTED | None |
| 10 | NOT STARTED | None |

## Actual files and interfaces
- **Root config**:
  - `.gitignore` — excludes `.env`, `.env.*` (keeps `.env.example` and `.env.example.md`), `*.key`/`*.pem`, `.venv/`, `node_modules/`, `data/`, `chroma/`, caches, and build outputs.
  - `compose.yaml` — optional PostgreSQL 16 loopback service (`127.0.0.1:${POSTGRES_PORT:-5432}:5432`) for Phase 05+.
  - `README.md` — updated with Phase 00 `uv` Python 3.12, backend, and frontend setup/test commands.
- **Backend configuration & core (`backend/`)**:
  - `backend/pyproject.toml`, `backend/uv.lock`, `backend/.env.example` — runtime pins (`fastapi==0.165.0`, `uvicorn==0.55.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.3`, `sqlalchemy==2.1.9`, `psycopg==3.3.9`, `psycopg-binary==3.3.9`) and dev pins (`pytest==8.4.2`, `httpx==0.29.0`, `ruff==0.17.6`, `mypy==1.20.2`).
  - `backend/app/core/config.py` — `Settings`, `get_settings()`; config keys: `APP_NAME`, `APP_VERSION`, `APP_ENV`, `API_HOST`, `API_PORT`, `LOG_LEVEL`, `CORS_ORIGINS`, `ALLOWED_LOCAL_ROOTS`, `DATABASE_URL`, `CHROMA_PERSIST_DIR`, `CHROMA_COLLECTION_PREFIX`, `EMBEDDING_MODEL` (`BAAI/bge-small-en-v1.5`), `EMBEDDING_MODEL_REVISION`, `EMBEDDING_DIMENSION` (`384`), `EMBEDDING_NORMALIZE` (`true`), `EMBEDDING_DEVICE` (`cpu`), `GROQ_MODEL` (`openai/gpt-oss-120b`), `GROQ_API_KEY` (empty), `ALLOW_EXTERNAL_LLM` (`false`), `PROVIDER_TIMEOUT_SECONDS` (`30`), `MAX_FILES` (`2000`), `MAX_FILE_BYTES` (`524288`), `MAX_TOTAL_BYTES` (`52428800`), `DEFAULT_SEARCH_HITS` (`10`), `MAX_SEARCH_HITS` (`20`), `MAX_TOOL_ROUNDS` (`6`), `MAX_CHAT_HISTORY_MESSAGES` (`20`), `MAX_CHAT_MESSAGE_CHARS` (`4000`).
  - `backend/app/core/errors.py` — `ErrorCode`, `AppError`, `InvalidInputError` (400), `NotFoundError` (404), `SnapshotNotReadyError` (409), `BudgetExceededError` (429), `ProviderUnavailableError` (503), `redact_secrets`, `to_error_envelope`.
  - `backend/app/core/logging.py` — `SecretRedactionFilter`, `JsonLogFormatter`, `configure_logging`.
- **Frozen domain contracts & protocols (`backend/app/contracts/`)**:
  - `backend/app/contracts/models.py` — `EntityId` (UUIDv4 `str` validated), `UtcDatetime`, `RelativePosixPath`, `LineNumber`, `new_entity_id`, enums (`RepoSourceKind`, `SnapshotStatus`, `JobKind`, `JobStatus`, `JobStage`, `SymbolKind`, `GraphNodeKind`, `EdgeKind`, `RetrievalMethod`, `SummaryScopeKind`, `ReportStatus`, `LLMMessageRole`, `LLMFinishReason`, `AllowedToolName`), models (`EmbeddingConfigMetadata`, `RepoInput`, `FileCandidate`, `Repository`, `Snapshot`, `Job`, `SourceFile`, `Symbol`, `ImportRef`, `ParseDiagnostic`, `ParseResult`, `GraphNode`, `Edge`, `UnresolvedReference`, `GraphResult`, `Chunk`, `SearchFilters`, `SearchHit`, `Citation`, `Answer`, `SummaryEvidence`, `SummaryRecord`, `Report`, `LLMToolCall`, `LLMMessage`, `LLMTokenUsage`, `LLMResult`, `ToolDefinition`).
  - `backend/app/contracts/protocols.py` — synchronous `@runtime_checkable` protocols: `RepositoryReader`, `Parser`, `Chunker`, `GraphBuilder`, `Embedder`, `VectorIndex`, `KeywordIndex`, `Retriever`, `GraphQuery`, `LLMProvider`, `Orchestrator`, `SummaryService`, `AnalysisService`, `RepositoryStore`, `SnapshotStore`, `JobStore`, `FileStore`, `SymbolStore`, `GraphStore`, `ChunkStore`, `SummaryStore`, `ReportStore`.
- **Frozen database schema (`backend/app/storage/`)**:
  - `backend/app/storage/schema.py` — SQLAlchemy 2 declarative `Base` and 12 tables (`repositories`, `snapshots`, `jobs`, `files`, `symbols`, `imports`, `graph_nodes`, `graph_edges`, `unresolved_references`, `chunks`, `summaries`, `reports`). No Alembic migrations yet (Phase 05).
- **Frozen API DTOs & shell (`backend/app/api/`, `backend/app/main.py`)**:
  - `backend/app/api/schemas.py` — `API_V1_PREFIX`, `DependencyState`, `HealthResponse`, `ErrorEnvelope`, `PaginatedResponse[T]`, `CreateRepositoryRequest`, `RepositoryJobAcceptedResponse`, `RepositorySummaryResponse`, `SnapshotSummaryResponse`, `RepositoryDetailResponse`, `JobStatusResponse`, `FileSummaryResponse`, `FileContentResponse`, `SymbolResponse`, `GraphResponse`, `SearchRequest`, `SearchResponse`, `ChatRequest`, `ChatResponse`, `ReportResponse`.
  - `backend/app/api/health.py`, `backend/app/main.py` — `create_app()`, `app`, `GET /api/v1/health`.
- **Deferred package placeholders**:
  - `backend/app/{ingestion,parsing,graph,retrieval,llm,intelligence,services}/__init__.py`, `backend/migrations/.gitkeep`.
- **Backend tests & fixtures (`backend/tests/`)**:
  - `backend/tests/fixtures/contracts_fixtures.py`
  - `backend/tests/unit/{test_config_and_errors.py,test_contracts.py,test_db_schema.py,test_secret_exclusion.py}`
  - `backend/tests/integration/test_health_api.py`
- **Frontend shell (`frontend/`)**:
  - `frontend/{package.json,package-lock.json,tsconfig.json,tsconfig.app.json,tsconfig.node.json,vite.config.ts,index.html}`
  - `frontend/src/{main.tsx,App.tsx,index.css,types/contracts.ts,api/client.ts}`
  - `frontend/src/{components,features,hooks}/.gitkeep`
  - `frontend/tests/{setup.ts,App.test.tsx}`
- **Mirrored documentation (`documentation/`)**:
  - `documentation/phases/00-foundation.md` and `documentation/code/<relative path>.md` for all authored source, test, and config files.

## Decisions and deviations
1. Local embedding default set to `BAAI/bge-small-en-v1.5` (384 dims, CPU, normalized); `Snapshot` and `EmbeddingConfigMetadata` record model, revision, dimension, and normalization flag.
2. Groq default model set to `openai/gpt-oss-120b` (not `llama-3.3-70b-versatile`) with `ALLOW_EXTERNAL_LLM=false`, sequential app-controlled tool calling, and hosted provider tools disabled.
3. Domain and storage repository protocols frozen as synchronous; PostgreSQL uses SQLAlchemy 2 + Psycopg 3.
4. `EntityId = str` (UUIDv4-validated) paired with SQLAlchemy `Uuid(as_uuid=False)` and timezone-aware UTC timestamps; `repositories.active_snapshot_id` uses `use_alter=True` FK to break circular DDL dependency with `snapshots`.
5. `ARCHITECTURE.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, and `README.md` updated to eliminate pre-freeze contradictions with these approved decisions.

## Pending file operations / integration proposals
None.

## Verification evidence
- **Git**: `git rev-parse --show-toplevel` -> `C:/Users/nitin/Projects/CodebaseIntelligence`
- **Backend** (`2026-11-30`, in `backend/`):
  - `.venv\Scripts\python.exe -m pytest tests -v` -> `38 passed, 1 warning in 2.50s`
  - `.venv\Scripts\ruff.exe check app tests` -> passed (`0` errors)
  - `.venv\Scripts\mypy.exe app` -> `Success: no issues found in 21 source files`
- **Frontend** (`2026-11-30`, in `frontend/`):
  - `npm test -- --run` -> `1 passed (1)` file, `3 passed (3)` tests (`tests/App.test.tsx`)
  - `npm run typecheck` -> `tsc -b --noEmit` passed (`0` errors)
  - `npm run build` -> `tsc -b && vite build` passed (`30 modules transformed`, `dist/` generated)
- **Manual checks**:
  - Git root isolation verified (`C:/Users/nitin/Projects/CodebaseIntelligence`).
  - Optional live browser smoke check (`uvicorn` + `npm run dev` at `http://127.0.0.1:5173`): not executed.

## Context Required for Next Phase
- **Next eligible phase**: `01` — Local ingestion to baseline RAG (`prompts/01-vertical-slice.md`).
- **Shared documents**: `MASTER_PROMPT.md`, `PROJECT_SPECIFICATION.md`, `ARCHITECTURE.md`, `AI_DEVELOPMENT_RULES.md`, `PHASE_PLAN.md`, `API_SPECIFICATION.md`, `DATABASE_SCHEMA.md`, `TESTING_STRATEGY.md`, `project_manifest.md`, `prompts/01-vertical-slice.md`, `documentation/phases/00-foundation.md`.
- **Actual source & contracts**: `backend/pyproject.toml`, `backend/.env.example`, `backend/app/core/{config.py,errors.py,logging.py}`, `backend/app/contracts/{models.py,protocols.py,__init__.py}`, `backend/app/storage/schema.py`, `backend/app/api/schemas.py`.
- **Tests & fixtures**: `backend/tests/fixtures/contracts_fixtures.py`, `backend/tests/unit/{test_config_and_errors.py,test_contracts.py,test_db_schema.py,test_secret_exclusion.py}`, `backend/tests/integration/test_health_api.py`.
- **Blockers / pending**: Recommended to commit Phase 00 as the baseline commit before beginning Phase 01.
