"""Initial PostgreSQL schema for Codebase Intelligence Platform.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-01 00:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    jsonb_variant = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

    op.create_table(
        "repositories",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("source_location", sa.String(length=1024), nullable=False),
        sa.Column("allow_external_llm", sa.Boolean(), nullable=False),
        sa.Column("active_snapshot_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "snapshots",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("repo_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("revision", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("parser_version", sa.String(length=64), nullable=False),
        sa.Column("embedding_model", sa.String(length=255), nullable=False),
        sa.Column("embedding_model_revision", sa.String(length=255), nullable=False),
        sa.Column("embedding_dimension", sa.Integer(), nullable=False),
        sa.Column("embedding_normalize", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_snapshots_repo_id_status", "snapshots", ["repo_id", "status"], unique=False)

    op.create_foreign_key(
        "fk_repositories_active_snapshot_id",
        "repositories",
        "snapshots",
        ["active_snapshot_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("repo_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("progress", sa.Float(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "progress IS NULL OR (progress >= 0.0 AND progress <= 1.0)",
            name="ck_jobs_progress_range",
        ),
        sa.ForeignKeyConstraint(["repo_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_jobs_repo_id_status", "jobs", ["repo_id", "status"], unique=False)

    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.Column("language", sa.String(length=64), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.CheckConstraint("line_count >= 0", name="ck_files_line_count_nonneg"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "path", name="uq_files_snapshot_path"),
    )

    op.create_table(
        "symbols",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("file_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("qualified_name", sa.String(length=512), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.CheckConstraint(
            "start_line >= 1 AND end_line >= start_line",
            name="ck_symbols_positive_line_span",
        ),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["symbols.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_symbols_file_id_qualified_name", "symbols", ["file_id", "qualified_name"], unique=False
    )

    op.create_table(
        "imports",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("file_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("module", sa.String(length=512), nullable=False),
        sa.Column("imported_name", sa.String(length=255), nullable=True),
        sa.Column("alias", sa.String(length=255), nullable=True),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.CheckConstraint("line >= 1", name="ck_imports_positive_line"),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_imports_file_id", "imports", ["file_id"], unique=False)

    op.create_table(
        "graph_nodes",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("file_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("symbol_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=512), nullable=False),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["symbol_id"], ["symbols.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_graph_nodes_snapshot_id_kind", "graph_nodes", ["snapshot_id", "kind"], unique=False
    )

    op.create_table(
        "graph_edges",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("source_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("target_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_file_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("evidence_line", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_graph_edges_confidence_range",
        ),
        sa.CheckConstraint("evidence_line >= 1", name="ck_graph_edges_positive_line"),
        sa.ForeignKeyConstraint(["evidence_file_id"], ["files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["graph_nodes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["graph_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_graph_edges_snapshot_id_source_target",
        "graph_edges",
        ["snapshot_id", "source_id", "target_id"],
        unique=False,
    )

    op.create_table(
        "unresolved_references",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("evidence_file_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("evidence_line", sa.Integer(), nullable=False),
        sa.Column("target_name", sa.String(length=512), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.CheckConstraint("evidence_line >= 1", name="ck_unresolved_positive_line"),
        sa.ForeignKeyConstraint(["evidence_file_id"], ["files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_unresolved_snapshot_id", "unresolved_references", ["snapshot_id"], unique=False
    )

    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("file_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("symbol_id", sa.Uuid(as_uuid=False), nullable=True),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.CheckConstraint(
            "start_line >= 1 AND end_line >= start_line",
            name="ck_chunks_positive_line_span",
        ),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["symbol_id"], ["symbols.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chunks_snapshot_id_file_id",
        "chunks",
        ["snapshot_id", "file_id"],
        unique=False,
    )

    op.create_table(
        "summaries",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("scope_kind", sa.String(length=32), nullable=False),
        sa.Column("scope_id", sa.String(length=512), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column("evidence", jsonb_variant, nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id",
            "scope_kind",
            "scope_id",
            name="uq_summaries_snapshot_scope",
        ),
    )

    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["snapshot_id"], ["snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reports_snapshot_id", "reports", ["snapshot_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_reports_snapshot_id", table_name="reports")
    op.drop_table("reports")

    op.drop_table("summaries")

    op.drop_index("ix_chunks_snapshot_id_file_id", table_name="chunks")
    op.drop_table("chunks")

    op.drop_index("ix_unresolved_snapshot_id", table_name="unresolved_references")
    op.drop_table("unresolved_references")

    op.drop_index("ix_graph_edges_snapshot_id_source_target", table_name="graph_edges")
    op.drop_table("graph_edges")

    op.drop_index("ix_graph_nodes_snapshot_id_kind", table_name="graph_nodes")
    op.drop_table("graph_nodes")

    op.drop_index("ix_imports_file_id", table_name="imports")
    op.drop_table("imports")

    op.drop_index("ix_symbols_file_id_qualified_name", table_name="symbols")
    op.drop_table("symbols")

    op.drop_table("files")

    op.drop_index("ix_jobs_repo_id_status", table_name="jobs")
    op.drop_table("jobs")

    op.drop_constraint("fk_repositories_active_snapshot_id", "repositories", type_="foreignkey")
    op.drop_index("ix_snapshots_repo_id_status", table_name="snapshots")
    op.drop_table("snapshots")

    op.drop_table("repositories")
