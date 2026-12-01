# Phase 05 Report — PostgreSQL Persistence, GitHub Ingestion & Background Jobs

- **Status:** `VERIFIED` *(all unit tests, live PostgreSQL 16.16 migration/integration tests, Ruff, Mypy strict, frontend typecheck/Vitest, `.env` Git check, and cross-DB role isolation checks passed on 2026-12-01)*
- **Authoritative Baseline:** Commit `8df89b5` + verified Phase 04 working tree
- **Target Database Stack:** Native Windows 64-bit PostgreSQL 16.16 (`127.0.0.1:5432`), SQLAlchemy 2 (sync), Psycopg 3 (`psycopg[binary]`), Alembic (`>=1.14.0,<2.0.0`), Python 3.12 (`backend/.venv`)

## 1. Summary of Changes & File Inventory

### Approved Contract Change (Decision 3 — Detached Deletion Job Retention)
- `backend/app/storage/schema.py` (`JobRow.repo_id`): `nullable=True`, `ForeignKey("repositories.id", ondelete="SET NULL")`. (`SnapshotRow.repo_id` remains `nullable=False, ondelete="CASCADE"`.)
- `backend/app/contracts/models.py` (`Job.repo_id`): updated to `EntityId | None = None`.
- `backend/app/contracts/protocols.py` (`JobStore`): updated docstring clarifying detached historical job retention after repo purge (`PostgresJobStore.create` continues requiring a valid non-null `repo_id`).
- `backend/app/api/schemas.py` (`JobStatusResponse.repo_id`): updated to `EntityId | None = None` (`RepositoryJobAcceptedResponse.repo_id` stays non-nullable `EntityId`).
- `frontend/src/types/contracts.ts` (`JobStatusDTO.repo_id`): updated to `EntityId | null`.
- `DATABASE_SCHEMA.md` & `API_SPECIFICATION.md`: updated to reflect nullable `jobs.repo_id` (`ON DELETE SET NULL`).

### Created Files (`CREATE`)
- `backend/alembic.ini`
- `backend/migrations/env.py`
- `backend/migrations/script.py.mako`
- `backend/migrations/versions/0001_initial_schema.py`
- `backend/app/ingestion/common.py`
- `backend/app/ingestion/github.py`
- `backend/app/storage/database.py`
- `backend/app/storage/postgres.py`
- `backend/app/services/snapshot_retriever.py`
- `backend/app/services/analysis_lifecycle.py`
- `backend/tests/unit/test_github_ingestion.py`
- `backend/tests/unit/test_database_probe_and_bm25_lifecycle.py`
- `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`
- 1:1 mirrored documentation under `documentation/code/backend/...` for all created files above + `documentation/code/backend/app/ingestion/__init__.py.md`

### Updated Files (`REPLACE`)
- `backend/pyproject.toml` (added `alembic>=1.14.0,<2.0.0` and promoted `httpx>=0.28.0,<1.0.0` to runtime `dependencies`)
- `backend/.env.example` (updated placeholder role/DB names + added `TEST_DATABASE_URL`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `MAX_CONCURRENT_JOBS`, `MAX_QUEUED_JOBS`, `GITHUB_REQUEST_TIMEOUT_SECONDS`, `GITHUB_MAX_ARCHIVE_BYTES`)
- `backend/app/core/config.py` (added & validated Phase 05 settings + `TEST_DATABASE_URL` secret redaction)
- `backend/app/ingestion/local.py` & `backend/app/ingestion/__init__.py` (reused `app/ingestion/common.py`)
- `backend/app/storage/__init__.py` (exported database & PostgreSQL stores)
- `backend/app/services/analysis_engine.py` & `backend/app/services/__init__.py` (added `analyze_candidates_for_snapshot` stage callback hook and `ConflictError` export while preserving `VerticalSliceService` and Phase 04 `IntegratedAnalysisEngine` behavior)
- `backend/tests/unit/test_db_schema.py` & `backend/tests/unit/test_contracts.py` (regression + Decision 3 assertions)
- Updated `documentation/code/...` mirrors for all modified files above

## 2. Key Architecture & Security Decisions

1. **Public GitHub ZIP Ingestion + Strict Commit SHA Resolution:** `GitHubRepositoryReader` resolves `default_branch` -> 40-char immutable commit SHA via `api.github.com` before streaming `zipball/{commit_sha}` with manual redirect-hop validation (`github.com`, `api.github.com`, `codeload.github.com`), HTTPS-only checks, elapsed deadline enforcement, streamed byte counting (`github_max_archive_bytes=52_428_800`), ZIP slip/symlink/FIFO rejection, bounded per-member decompression read (`max_file_bytes + 1`), and shared `ingestion/common.py` filters. No external `git` subprocess or repo code execution is used.
2. **PostgreSQL Authoritative / Derived Stores Boundary:** `PostgresStorageBundle` implements all 9 frozen storage protocols using short-lived `session_scope()` transactions (`autoflush=False, expire_on_commit=False`, `pool_pre_ping=True`). Active snapshots are switched (`set_active_snapshot`) only after full ingestion, persistence, BM25 indexing, and Chroma indexing succeed (`SnapshotStatus.READY`).
3. **Historical Snapshot Retention & Lazy BM25 Rebuild:** Reindexing allocates a fresh `STAGING` snapshot while preserving historical `READY` snapshots in PostgreSQL and Chroma. Non-active BM25 state may be evicted from RAM; `SnapshotAwareRetriever` verifies `SnapshotStatus.READY`, guards per-snapshot locks to avoid duplicate concurrent rebuilds, and reconstructs missing BM25 state deterministically from `PostgresChunkStore` without silently degrading to vector-only search.
4. **Bounded Single-Process Background Worker & Atomic Deletion:** `PostgresAnalysisService` enforces `max_concurrent_jobs=1`, `max_queued_jobs=10`, and per-repository/per-source active job conflict guards. Repository deletion first marks snapshots `DELETING` and clears `active_snapshot_id`, idempotently purges Chroma and BM25 across all historical snapshots, and then commits `Job(SUCCEEDED, DELETING, 1.0)` + `DELETE FROM repositories` inside one PostgreSQL transaction (`ON DELETE SET NULL` retains the completed job with `repo_id=None`).
5. **Startup Recovery & Health Probe:** `recover_on_startup` and `postgres_database_probe` are independently callable and tested, leaving `backend/app/main.py` and `backend/app/api/health.py` untouched until Phase 08 lifespan/route wiring.

## 3. Phase 08 Future Integration Requirements

When wiring FastAPI routes & app lifespan in **Phase 08**:
1. Construct shared `Engine` via `create_db_engine(settings.database_url.get_secret_value(), pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow)` and `PostgresStorageBundle(engine=engine)`.
2. Call `recover_on_startup(storage, vector_index, keyword_index, has_active_workers=analysis_service.has_active_workers)` inside FastAPI lifespan startup **before** accepting API requests, and call `analysis_service.shutdown(wait=True)` + `engine.dispose()` on shutdown.
3. Attach `app.state.database_probe = postgres_database_probe` in `create_app()` so `GET /api/v1/health` executes bounded live `SELECT 1` readiness probes.
4. Wire `SnapshotAwareRetriever` and `PostgresAnalysisService` behind the `/api/v1/repositories`, `/jobs`, `/snapshots`, `/search`, `/chat`, and `/report` endpoints, ensuring frontend/API consumers handle `JobStatusResponse.repo_id: EntityId | None` cleanly on completed `delete` jobs.

## 4. Test Execution Results (`VERIFIED` — 2026-12-01)

1. **Dependencies & Alembic (`backend/`):**
   - `uv lock` -> **PASSED** (`Resolved 141 packages`)
   - `uv sync --extra dev` -> **PASSED** (`Checked 120 packages`)
   - `.venv\Scripts\alembic.exe upgrade head` & `.venv\Scripts\alembic.exe current` -> **PASSED** (`0001_initial_schema (head)` on `codeintel_dev`)
   - `.venv\Scripts\alembic.exe -x db_env=test upgrade head` & `.venv\Scripts\alembic.exe -x db_env=test current` -> **PASSED** (`0001_initial_schema (head)` on `codeintel_test`)
2. **Backend Automated Tests, Lint & Strict Types (`backend/`):**
   - `.venv\Scripts\python.exe -m pytest tests -v` -> **99 passed in 6.95s** (0 failed, 0 skipped, 0 warnings — covers Phases 00–05 unit tests + real PostgreSQL 16.16 migration round-trip & lifecycle integration tests)
   - `.venv\Scripts\ruff.exe check app tests migrations` -> **All checks passed!**
   - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 46 source files**
3. **Frontend DTO Contract Checks (`frontend/`):**
   - `npm run typecheck` (`tsc -b --noEmit`) -> **PASSED** (0 errors)
   - `npm test -- --run` -> **PASSED** (3 passed in 1 test file)
4. **Manual Security & Database Isolation Checks:**
   - `git check-ignore -v backend/.env` -> **PASSED** (`.gitignore:35:.env backend/.env`)
   - `psql -U codeintel_app -d codeintel_dev` & `psql -U codeintel_test_app -d codeintel_test` -> **PASSED**
   - `psql -U codeintel_app -d codeintel_test` -> **DENIED as expected** (`permission denied for database "codeintel_test"`)
   - `psql -U codeintel_test_app -d codeintel_dev` -> **DENIED as expected** (`permission denied for database "codeintel_dev"`)

## 5. Known Limitations

- **ZIP Ingestion Scope:** Public GitHub ZIP ingestion does not include `.git` history, Git submodules, or Git LFS object contents, and unauthenticated GitHub REST metadata lookups are subject to GitHub's hourly IP rate limits.
- **Single-Process Worker Model:** Concurrency bounds (`max_concurrent_jobs`, `max_queued_jobs`) and per-snapshot BM25 rebuild locks apply within a single FastAPI worker process (consistent with `ARCHITECTURE.md`; scaling to multiple OS workers would require moving job locks/queues out of process).
- **Historical Snapshot Retention:** Prior `READY` snapshots remain stored indefinitely in PostgreSQL and Chroma until explicit repository deletion (`delete_repository`); automatic snapshot pruning is deferred.
- **Database Provisioning Prerequisite:** Automated PostgreSQL integration tests require native PostgreSQL 16.16 `codeintel_test` + `codeintel_test_app` configured via `TEST_DATABASE_URL` in `backend/.env` and explicitly refuse targeting `codeintel_dev`, `codeintel_app`, or `postgres`.

## 6. Context Required for Next Phase
- **Next eligible phases:** Phase 06 (`prompts/06-intelligence.md`), Phase 07 (`prompts/07-frontend.md`), and upon Phase 06/07 verification -> Phase 08 (`prompts/08-api.md`).
- **Authoritative baseline:** Phases 00–05 `VERIFIED` (commit Phase 04–05 working tree recommended before branching).
- **Key files for downstream phases:** `backend/app/storage/{schema.py,database.py,postgres.py}`, `backend/app/ingestion/{common.py,local.py,github.py}`, `backend/app/services/{analysis_engine.py,snapshot_retriever.py,analysis_lifecycle.py}`, `backend/app/contracts/{models.py,protocols.py}`, `backend/app/api/schemas.py`, `frontend/src/types/contracts.ts`, `DATABASE_SCHEMA.md`, `API_SPECIFICATION.md`, `project_manifest.md`.
- **Pending blockers:** None for Phases 06 and 07; `backend/app/main.py` and `backend/app/api/health.py` wiring deferred to Phase 08 per Decision 4.
