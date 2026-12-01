"""Frozen SQLAlchemy 2 table definitions matching DATABASE_SCHEMA.md (migrations in Phase 05)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utc_now() -> datetime:
    return datetime.now(UTC)


JSONBVariant = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for authoritative PostgreSQL tables."""


class RepositoryRow(Base):
    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_location: Mapped[str] = mapped_column(String(1024), nullable=False)
    allow_external_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active_snapshot_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey(
            "snapshots.id",
            name="fk_repositories_active_snapshot_id",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class SnapshotRow(Base):
    __tablename__ = "snapshots"
    __table_args__ = (Index("ix_snapshots_repo_id_status", "repo_id", "status"),)

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    repo_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    revision: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    embedding_model_revision: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding_normalize: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class JobRow(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "progress IS NULL OR (progress >= 0.0 AND progress <= 1.0)",
            name="ck_jobs_progress_range",
        ),
        Index("ix_jobs_repo_id_status", "repo_id", "status"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    repo_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True,
    )
    snapshot_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class FileRow(Base):
    __tablename__ = "files"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "path", name="uq_files_snapshot_path"),
        CheckConstraint("line_count >= 0", name="ck_files_line_count_nonneg"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    language: Mapped[str] = mapped_column(String(64), nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False)


class SymbolRow(Base):
    __tablename__ = "symbols"
    __table_args__ = (
        CheckConstraint(
            "start_line >= 1 AND end_line >= start_line",
            name="ck_symbols_positive_line_span",
        ),
        Index("ix_symbols_file_id_qualified_name", "file_id", "qualified_name"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    file_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    qualified_name: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("symbols.id", ondelete="SET NULL"),
        nullable=True,
    )


class ImportRow(Base):
    __tablename__ = "imports"
    __table_args__ = (
        CheckConstraint("line >= 1", name="ck_imports_positive_line"),
        Index("ix_imports_file_id", "file_id"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    file_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    module: Mapped[str] = mapped_column(String(512), nullable=False)
    imported_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alias: Mapped[str | None] = mapped_column(String(255), nullable=True)
    line: Mapped[int] = mapped_column(Integer, nullable=False)


class GraphNodeRow(Base):
    __tablename__ = "graph_nodes"
    __table_args__ = (Index("ix_graph_nodes_snapshot_id_kind", "snapshot_id", "kind"),)

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    file_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=True,
    )
    symbol_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("symbols.id", ondelete="CASCADE"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(512), nullable=False)


class GraphEdgeRow(Base):
    __tablename__ = "graph_edges"
    __table_args__ = (
        CheckConstraint("evidence_line >= 1", name="ck_graph_edges_positive_line"),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_graph_edges_confidence_range",
        ),
        Index("ix_graph_edges_snapshot_id_source_target", "snapshot_id", "source_id", "target_id"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("graph_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("graph_nodes.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_file_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_line: Mapped[int] = mapped_column(Integer, nullable=False)


class UnresolvedReferenceRow(Base):
    __tablename__ = "unresolved_references"
    __table_args__ = (
        CheckConstraint("evidence_line >= 1", name="ck_unresolved_positive_line"),
        Index("ix_unresolved_snapshot_id", "snapshot_id"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_file_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    evidence_line: Mapped[int] = mapped_column(Integer, nullable=False)
    target_name: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)


class ChunkRow(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint(
            "start_line >= 1 AND end_line >= start_line",
            name="ck_chunks_positive_line_span",
        ),
        Index("ix_chunks_snapshot_id_file_id", "snapshot_id", "file_id"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    file_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    symbol_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("symbols.id", ondelete="SET NULL"),
        nullable=True,
    )
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)


class SummaryRow(Base):
    __tablename__ = "summaries"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id",
            "scope_kind",
            "scope_id",
            name="uq_summaries_snapshot_scope",
        ),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    scope_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(512), nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBVariant, nullable=False, default=list
    )
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )


class ReportRow(Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_snapshot_id", "snapshot_id"),)

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
