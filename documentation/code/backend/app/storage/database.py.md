# `backend/app/storage/database.py`

## Purpose
Provides synchronous SQLAlchemy 2 + Psycopg 3 engine construction, thread-safe `sessionmaker`, transactional `session_scope` management, and a bounded independent `postgres_database_probe` health check.

## Functions
- `validate_database_url(database_url) -> str`: ensures non-empty `postgresql*` SQLAlchemy URL containing hostname and database name.
- `create_db_engine(database_url, *, pool_size=5, max_overflow=2, pool_timeout_seconds=30, connect_timeout_seconds=10) -> Engine`: builds an engine with `pool_pre_ping=True`, psycopg `connect_timeout`, and `future=True`.
- `create_session_factory(engine) -> sessionmaker[Session]`: configures `autoflush=False, expire_on_commit=False`.
- `session_scope(session_factory) -> Iterator[Session]`: commits on clean exit, rolls back on exception, always closes session cleanly per worker/request unit of work.
- `check_engine_connectivity(engine) -> bool`: executes bounded `SELECT 1`.
- `postgres_database_probe(settings: Settings, *, timeout_seconds=3) -> DependencyState`: returns `NOT_CONFIGURED` if `database_url` is blank, `READY` when ephemeral bounded `SELECT 1` succeeds, or `UNAVAILABLE` without exposing URLs or credentials.

## Design Rationale & Security
- Short-lived per-unit sessions via `session_scope` prevent sharing non-thread-safe SQLAlchemy `Session` objects across background `ThreadPoolExecutor` worker threads.
- Keeping `postgres_database_probe` decoupled from FastAPI routes in Phase 05 lets Phase 08 wire `/api/v1/health` cleanly without modifying frozen route files prematurely.
- Tested in `backend/tests/unit/test_database_probe_and_bm25_lifecycle.py` and `backend/tests/integration/test_postgres_persistence_and_lifecycle.py`.

## Interview Questions & Answers
1. **Why set `expire_on_commit=False` on the session factory?**
   Storage methods map ORM rows into frozen Pydantic contract objects inside `session_scope` and close the session; `expire_on_commit=False` avoids unnecessary extra `SELECT` round-trips immediately after `commit()` or `flush()`.
2. **Why enable `pool_pre_ping=True`?**
   Native local PostgreSQL restarts or idle TCP drops can leave stale sockets in the pool; `pool_pre_ping` transparently tests and recycles stale connections before query execution.
