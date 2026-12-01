"""Synchronous SQLAlchemy 2 engine, session lifecycle, and bounded PostgreSQL health probe."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlparse

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.schemas import DependencyState
from app.core.config import Settings
from app.core.errors import InvalidInputError

DEFAULT_PROBE_TIMEOUT_SECONDS = 3


def validate_database_url(database_url: str) -> str:
    """Validate and return a non-empty SQLAlchemy PostgreSQL connection URL."""
    cleaned = database_url.strip()
    if not cleaned:
        raise InvalidInputError("Database URL must not be empty.")
    parsed = urlparse(cleaned)
    if not parsed.scheme.startswith("postgresql"):
        raise InvalidInputError(
            "Database URL must use a PostgreSQL SQLAlchemy dialect (postgresql+psycopg)."
        )
    if not parsed.hostname or not parsed.path.lstrip("/"):
        raise InvalidInputError("Database URL must include both hostname and database name.")
    return cleaned


def create_db_engine(
    database_url: str,
    *,
    pool_size: int = 5,
    max_overflow: int = 2,
    pool_timeout_seconds: int = 30,
    connect_timeout_seconds: int = 10,
) -> Engine:
    """Create a pooled synchronous SQLAlchemy 2 engine for PostgreSQL + Psycopg 3."""
    if pool_size < 1:
        raise InvalidInputError("db_pool_size must be >= 1.")
    if max_overflow < 0:
        raise InvalidInputError("db_max_overflow must be >= 0.")
    if pool_timeout_seconds < 1 or connect_timeout_seconds < 1:
        raise InvalidInputError("Database timeout settings must be >= 1 second.")

    validated_url = validate_database_url(database_url)
    return create_engine(
        validated_url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout_seconds,
        connect_args={"connect_timeout": connect_timeout_seconds},
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a thread-safe sessionmaker yielding short-lived Session instances."""
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Provide a transactional Session scope with automatic commit, rollback, and close."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_engine_connectivity(engine: Engine) -> bool:
    """Run a minimal read-only SELECT 1 query against an existing SQLAlchemy engine."""
    try:
        with engine.connect() as connection:
            value = connection.execute(text("SELECT 1")).scalar_one_or_none()
        return value == 1
    except Exception:
        return False


def postgres_database_probe(
    settings: Settings,
    *,
    timeout_seconds: int = DEFAULT_PROBE_TIMEOUT_SECONDS,
) -> DependencyState:
    """Probe PostgreSQL readiness conservatively without exposing credentials or internals."""
    raw_url = settings.database_url.get_secret_value().strip()
    if not raw_url:
        return DependencyState.NOT_CONFIGURED

    bounded_timeout = max(1, int(timeout_seconds))
    engine: Engine | None = None
    try:
        engine = create_db_engine(
            raw_url,
            pool_size=1,
            max_overflow=0,
            pool_timeout_seconds=bounded_timeout,
            connect_timeout_seconds=bounded_timeout,
        )
        return (
            DependencyState.READY
            if check_engine_connectivity(engine)
            else DependencyState.UNAVAILABLE
        )
    except Exception:
        return DependencyState.UNAVAILABLE
    finally:
        if engine is not None:
            engine.dispose()
