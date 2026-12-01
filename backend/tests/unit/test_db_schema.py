"""
Purpose:
    Verify the frozen SQLAlchemy 2 table schema against DATABASE_SCHEMA.md without
    requiring a running PostgreSQL instance or Docker.

Coverage:
    - Presence of all 12 authoritative tables.
    - Required columns, UUID primary keys, timezone-aware UTC timestamps, nullable flags,
      foreign keys, cascade rules, unique constraints, check constraints, and indexes.
    - Offline DDL generation using SQLAlchemy's PostgreSQL dialect.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with SQLAlchemy 2 installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_db_schema.py -v

Expected Results:
    All tests pass with exit code 0; PostgreSQL DDL compiles cleanly offline.
"""

from __future__ import annotations

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from app.storage.schema import Base


def test_expected_tables_exist() -> None:
    expected_tables = {
        "repositories",
        "snapshots",
        "jobs",
        "files",
        "symbols",
        "imports",
        "graph_nodes",
        "graph_edges",
        "unresolved_references",
        "chunks",
        "summaries",
        "reports",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables


def test_required_columns_constraints_and_indexes() -> None:
    tables = Base.metadata.tables

    assert "active_snapshot_id" in tables["repositories"].c
    assert tables["repositories"].c.active_snapshot_id.nullable is True
    assert tables["repositories"].c.allow_external_llm.nullable is False

    jobs_repo_col = tables["jobs"].c.repo_id
    assert jobs_repo_col.nullable is True
    job_repo_fks = [
        fk for fk in tables["jobs"].foreign_keys if fk.column.table.name == "repositories"
    ]
    assert len(job_repo_fks) == 1
    assert job_repo_fks[0].ondelete == "SET NULL"

    snap_repo_col = tables["snapshots"].c.repo_id
    assert snap_repo_col.nullable is False
    snap_repo_fks = [
        fk for fk in tables["snapshots"].foreign_keys if fk.column.table.name == "repositories"
    ]
    assert len(snap_repo_fks) == 1
    assert snap_repo_fks[0].ondelete == "CASCADE"

    snap_cols = tables["snapshots"].c
    for col in (
        "id",
        "repo_id",
        "revision",
        "status",
        "parser_version",
        "embedding_model",
        "embedding_model_revision",
        "embedding_dimension",
        "embedding_normalize",
        "created_at",
    ):
        assert col in snap_cols

    snap_indexes = {idx.name for idx in tables["snapshots"].indexes}
    assert "ix_snapshots_repo_id_status" in snap_indexes

    file_constraints = {c.name for c in tables["files"].constraints}
    assert "uq_files_snapshot_path" in file_constraints
    assert "ck_files_line_count_nonneg" in file_constraints

    sym_constraints = {c.name for c in tables["symbols"].constraints}
    assert "ck_symbols_positive_line_span" in sym_constraints

    chunk_constraints = {c.name for c in tables["chunks"].constraints}
    assert "ck_chunks_positive_line_span" in chunk_constraints


def test_postgresql_ddl_compiles_offline() -> None:
    dialect = postgresql.dialect()
    statements = [
        str(CreateTable(table).compile(dialect=dialect))
        for table in Base.metadata.sorted_tables
    ]
    joined = "\n".join(statements)
    assert "CREATE TABLE repositories" in joined
    assert "CREATE TABLE snapshots" in joined
    assert "JSONB" in joined
    assert "UUID" in joined
    assert "TIMESTAMP WITH TIME ZONE" in joined
