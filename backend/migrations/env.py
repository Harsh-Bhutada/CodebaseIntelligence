"""Alembic migration environment targeting the frozen SQLAlchemy Base metadata."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import Settings
from app.storage.schema import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_migration_url() -> str:
    """Resolve the target PostgreSQL URL without falling back from test to dev targets."""
    x_args = context.get_x_argument(as_dictionary=True)
    explicit_url = str(x_args.get("db_url", "")).strip()
    if explicit_url:
        return explicit_url

    settings = Settings()
    db_env = str(x_args.get("db_env", "")).strip().lower()
    if db_env == "test":
        test_url = (
            os.environ.get("TEST_DATABASE_URL", "").strip()
            or settings.test_database_url.get_secret_value().strip()
        )
        if not test_url:
            raise RuntimeError(
                "TEST_DATABASE_URL must be configured when running Alembic with `-x db_env=test`."
            )
        return test_url

    alembic_env_url = os.environ.get("ALEMBIC_DATABASE_URL", "").strip()
    if alembic_env_url:
        return alembic_env_url

    dev_url = (
        os.environ.get("DATABASE_URL", "").strip()
        or settings.database_url.get_secret_value().strip()
    )
    if not dev_url:
        raise RuntimeError(
            "DATABASE_URL must be configured (via backend/.env, environment, or `-x db_url=...`)."
        )
    return dev_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' SQL script emission mode."""
    url = _resolve_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using an ephemeral PostgreSQL engine."""
    url = _resolve_migration_url()
    connectable = create_engine(url, poolclass=pool.NullPool, future=True)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
