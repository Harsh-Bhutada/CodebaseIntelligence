"""PostgreSQL SQLAlchemy 2 storage adapters implementing all frozen storage protocols."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.contracts.models import (
    Chunk,
    Edge,
    EdgeKind,
    EntityId,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    ImportRef,
    Job,
    JobKind,
    JobStage,
    JobStatus,
    Report,
    ReportStatus,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    SummaryEvidence,
    SummaryRecord,
    SummaryScopeKind,
    Symbol,
    SymbolKind,
    UnresolvedReference,
)
from app.contracts.models import (
    new_entity_id as _new_entity_id,
)
from app.core.errors import InvalidInputError, NotFoundError, SnapshotNotReadyError, redact_secrets
from app.storage.database import create_session_factory, session_scope
from app.storage.schema import (
    ChunkRow,
    FileRow,
    GraphEdgeRow,
    GraphNodeRow,
    ImportRow,
    JobRow,
    ReportRow,
    RepositoryRow,
    SnapshotRow,
    SummaryRow,
    SymbolRow,
    UnresolvedReferenceRow,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_pagination(limit: int, offset: int) -> None:
    if limit < 1:
        raise InvalidInputError("Pagination limit must be >= 1.")
    if offset < 0:
        raise InvalidInputError("Pagination offset must be >= 0.")


def _truncate_error_message(message: str | None) -> str | None:
    if message is None:
        return None
    sanitized = redact_secrets(message)
    return sanitized[:2000]


def _row_to_repository(row: RepositoryRow) -> Repository:
    return Repository(
        id=row.id,
        name=row.name,
        source_kind=RepoSourceKind(row.source_kind),
        source_location=row.source_location,
        allow_external_llm=row.allow_external_llm,
        active_snapshot_id=row.active_snapshot_id,
        created_at=_as_utc(row.created_at),
    )


def _row_to_snapshot(row: SnapshotRow) -> Snapshot:
    return Snapshot(
        id=row.id,
        repo_id=row.repo_id,
        revision=row.revision,
        status=SnapshotStatus(row.status),
        parser_version=row.parser_version,
        embedding_model=row.embedding_model,
        embedding_model_revision=row.embedding_model_revision,
        embedding_dimension=row.embedding_dimension,
        embedding_normalize=row.embedding_normalize,
        created_at=_as_utc(row.created_at),
    )


def _row_to_job(row: JobRow) -> Job:
    return Job(
        id=row.id,
        repo_id=row.repo_id,
        snapshot_id=row.snapshot_id,
        kind=JobKind(row.kind),
        status=JobStatus(row.status),
        stage=JobStage(row.stage),
        progress=row.progress,
        error_code=row.error_code,
        error_message=row.error_message,
        created_at=_as_utc(row.created_at),
        updated_at=_as_utc(row.updated_at),
    )


def _row_to_file(row: FileRow) -> SourceFile:
    return SourceFile(
        id=row.id,
        snapshot_id=row.snapshot_id,
        path=row.path,
        content=row.content,
        content_hash=row.content_hash,
        language=row.language,
        line_count=row.line_count,
    )


def _row_to_symbol(row: SymbolRow) -> Symbol:
    return Symbol(
        id=row.id,
        file_id=row.file_id,
        qualified_name=row.qualified_name,
        kind=SymbolKind(row.kind),
        start_line=row.start_line,
        end_line=row.end_line,
        parent_id=row.parent_id,
    )


def _row_to_import(row: ImportRow) -> ImportRef:
    return ImportRef(
        id=row.id,
        file_id=row.file_id,
        module=row.module,
        imported_name=row.imported_name,
        alias=row.alias,
        line=row.line,
    )


def _row_to_graph_node(row: GraphNodeRow) -> GraphNode:
    return GraphNode(
        id=row.id,
        snapshot_id=row.snapshot_id,
        file_id=row.file_id,
        symbol_id=row.symbol_id,
        kind=GraphNodeKind(row.kind),
        label=row.label,
    )


def _row_to_edge(row: GraphEdgeRow) -> Edge:
    return Edge(
        id=row.id,
        snapshot_id=row.snapshot_id,
        source_id=row.source_id,
        target_id=row.target_id,
        kind=EdgeKind(row.kind),
        confidence=row.confidence,
        evidence_file_id=row.evidence_file_id,
        evidence_line=row.evidence_line,
    )


def _row_to_unresolved(row: UnresolvedReferenceRow) -> UnresolvedReference:
    return UnresolvedReference(
        id=row.id,
        snapshot_id=row.snapshot_id,
        evidence_file_id=row.evidence_file_id,
        evidence_line=row.evidence_line,
        target_name=row.target_name,
        kind=EdgeKind(row.kind),
        reason=row.reason,
    )


def _row_to_chunk(row: ChunkRow, path: str) -> Chunk:
    return Chunk(
        id=row.id,
        snapshot_id=row.snapshot_id,
        file_id=row.file_id,
        path=path,
        start_line=row.start_line,
        end_line=row.end_line,
        text=row.text,
        symbol_id=row.symbol_id,
        content_hash=row.content_hash,
    )


def _row_to_summary(row: SummaryRow) -> SummaryRecord:
    return SummaryRecord(
        id=row.id,
        snapshot_id=row.snapshot_id,
        scope_kind=SummaryScopeKind(row.scope_kind),
        scope_id=row.scope_id,
        markdown=row.markdown,
        evidence=[SummaryEvidence.model_validate(item) for item in row.evidence],
        model=row.model,
        created_at=_as_utc(row.created_at),
    )


def _row_to_report(row: ReportRow) -> Report:
    return Report(
        id=row.id,
        snapshot_id=row.snapshot_id,
        status=ReportStatus(row.status),
        markdown=row.markdown,
        model=row.model,
        created_at=_as_utc(row.created_at),
    )


class PostgresRepositoryStore:
    """PostgreSQL implementation of RepositoryStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, repo: Repository) -> Repository:
        with session_scope(self._session_factory) as session:
            row = RepositoryRow(
                id=repo.id,
                name=repo.name,
                source_kind=repo.source_kind.value,
                source_location=repo.source_location,
                allow_external_llm=repo.allow_external_llm,
                active_snapshot_id=repo.active_snapshot_id,
                created_at=_as_utc(repo.created_at),
            )
            session.add(row)
            session.flush()
            return _row_to_repository(row)

    def get(self, repo_id: EntityId) -> Repository | None:
        with session_scope(self._session_factory) as session:
            row = session.get(RepositoryRow, repo_id)
            return _row_to_repository(row) if row is not None else None

    def list_paginated(self, limit: int, offset: int) -> tuple[list[Repository], int]:
        _validate_pagination(limit, offset)
        with session_scope(self._session_factory) as session:
            total = int(session.scalar(select(func.count()).select_from(RepositoryRow)) or 0)
            rows = session.scalars(
                select(RepositoryRow)
                .order_by(RepositoryRow.created_at.desc(), RepositoryRow.id.asc())
                .limit(limit)
                .offset(offset)
            ).all()
            return [_row_to_repository(row) for row in rows], total

    def set_active_snapshot(
        self, repo_id: EntityId, snapshot_id: EntityId | None
    ) -> Repository:
        with session_scope(self._session_factory) as session:
            repo_row = session.get(RepositoryRow, repo_id)
            if repo_row is None:
                raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

            if snapshot_id is not None:
                snap_row = session.get(SnapshotRow, snapshot_id)
                if snap_row is None:
                    raise NotFoundError(
                        "Snapshot not found.", details={"snapshot_id": snapshot_id}
                    )
                if snap_row.repo_id != repo_id:
                    raise InvalidInputError(
                        "Snapshot does not belong to target repository.",
                        details={"repo_id": repo_id, "snapshot_id": snapshot_id},
                    )
                if snap_row.status != SnapshotStatus.READY.value:
                    raise SnapshotNotReadyError(
                        "Only READY snapshots can be activated.",
                        details={"snapshot_id": snapshot_id, "status": snap_row.status},
                    )

            repo_row.active_snapshot_id = snapshot_id
            session.flush()
            return _row_to_repository(repo_row)

    def delete(self, repo_id: EntityId) -> None:
        with session_scope(self._session_factory) as session:
            session.execute(
                update(RepositoryRow)
                .where(RepositoryRow.id == repo_id)
                .values(active_snapshot_id=None)
            )
            session.execute(delete(RepositoryRow).where(RepositoryRow.id == repo_id))


class PostgresSnapshotStore:
    """PostgreSQL implementation of SnapshotStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, snapshot: Snapshot) -> Snapshot:
        with session_scope(self._session_factory) as session:
            if session.get(RepositoryRow, snapshot.repo_id) is None:
                raise NotFoundError(
                    "Repository not found for snapshot.",
                    details={"repo_id": snapshot.repo_id},
                )
            row = SnapshotRow(
                id=snapshot.id,
                repo_id=snapshot.repo_id,
                revision=snapshot.revision,
                status=snapshot.status.value,
                parser_version=snapshot.parser_version,
                embedding_model=snapshot.embedding_model,
                embedding_model_revision=snapshot.embedding_model_revision,
                embedding_dimension=snapshot.embedding_dimension,
                embedding_normalize=snapshot.embedding_normalize,
                created_at=_as_utc(snapshot.created_at),
            )
            session.add(row)
            session.flush()
            return _row_to_snapshot(row)

    def get(self, snapshot_id: EntityId) -> Snapshot | None:
        with session_scope(self._session_factory) as session:
            row = session.get(SnapshotRow, snapshot_id)
            return _row_to_snapshot(row) if row is not None else None

    def list_by_repo(self, repo_id: EntityId) -> list[Snapshot]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(SnapshotRow)
                .where(SnapshotRow.repo_id == repo_id)
                .order_by(SnapshotRow.created_at.desc(), SnapshotRow.id.asc())
            ).all()
            return [_row_to_snapshot(row) for row in rows]

    def update_status(self, snapshot_id: EntityId, status: SnapshotStatus) -> Snapshot:
        with session_scope(self._session_factory) as session:
            row = session.get(SnapshotRow, snapshot_id)
            if row is None:
                raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
            row.status = status.value
            session.flush()
            return _row_to_snapshot(row)

    def delete(self, snapshot_id: EntityId) -> None:
        with session_scope(self._session_factory) as session:
            session.execute(
                update(RepositoryRow)
                .where(RepositoryRow.active_snapshot_id == snapshot_id)
                .values(active_snapshot_id=None)
            )
            session.execute(delete(SnapshotRow).where(SnapshotRow.id == snapshot_id))


class PostgresJobStore:
    """PostgreSQL implementation of JobStore supporting detached historical deletion jobs."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, job: Job) -> Job:
        if job.repo_id is None:
            raise InvalidInputError("New jobs must specify a valid repository ID.")

        with session_scope(self._session_factory) as session:
            if session.get(RepositoryRow, job.repo_id) is None:
                raise NotFoundError(
                    "Repository not found for job.", details={"repo_id": job.repo_id}
                )
            row = JobRow(
                id=job.id,
                repo_id=job.repo_id,
                snapshot_id=job.snapshot_id,
                kind=job.kind.value,
                status=job.status.value,
                stage=job.stage.value,
                progress=job.progress,
                error_code=job.error_code,
                error_message=_truncate_error_message(job.error_message),
                created_at=_as_utc(job.created_at),
                updated_at=_as_utc(job.updated_at),
            )
            session.add(row)
            session.flush()
            return _row_to_job(row)

    def get(self, job_id: EntityId) -> Job | None:
        with session_scope(self._session_factory) as session:
            row = session.get(JobRow, job_id)
            return _row_to_job(row) if row is not None else None

    def update_progress(
        self,
        job_id: EntityId,
        status: JobStatus,
        stage: JobStage,
        progress: float | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> Job:
        if progress is not None and (progress < 0.0 or progress > 1.0):
            raise InvalidInputError("Job progress must be within [0.0, 1.0].")

        with session_scope(self._session_factory) as session:
            row = session.get(JobRow, job_id)
            if row is None:
                raise NotFoundError("Job not found.", details={"job_id": job_id})
            row.status = status.value
            row.stage = stage.value
            if progress is not None:
                row.progress = progress
            row.error_code = error_code[:64] if error_code else None
            row.error_message = _truncate_error_message(error_message)
            row.updated_at = _utc_now()
            session.flush()
            return _row_to_job(row)

    def attach_snapshot(self, job_id: EntityId, snapshot_id: EntityId | None) -> Job:
        """Associate a created staging snapshot ID with an active job record."""
        with session_scope(self._session_factory) as session:
            row = session.get(JobRow, job_id)
            if row is None:
                raise NotFoundError("Job not found.", details={"job_id": job_id})
            row.snapshot_id = snapshot_id
            row.updated_at = _utc_now()
            session.flush()
            return _row_to_job(row)

    def has_active_job(self, repo_id: EntityId) -> bool:
        """Return True if repo_id currently has any QUEUED or RUNNING job."""
        with session_scope(self._session_factory) as session:
            found = session.scalar(
                select(JobRow.id)
                .where(
                    JobRow.repo_id == repo_id,
                    JobRow.status.in_((JobStatus.QUEUED.value, JobStatus.RUNNING.value)),
                )
                .limit(1)
            )
            return found is not None

    def list_by_repo(self, repo_id: EntityId) -> list[Job]:
        """List jobs currently associated with repo_id, newest first."""
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(JobRow)
                .where(JobRow.repo_id == repo_id)
                .order_by(JobRow.created_at.desc(), JobRow.id.asc())
            ).all()
            return [_row_to_job(row) for row in rows]

    def mark_interrupted_failed(self) -> int:
        with session_scope(self._session_factory) as session:
            job_ids = list(
                session.scalars(
                    select(JobRow.id).where(
                        JobRow.status.in_((JobStatus.QUEUED.value, JobStatus.RUNNING.value))
                    )
                ).all()
            )
            if job_ids:
                session.execute(
                    update(JobRow)
                    .where(JobRow.id.in_(job_ids))
                    .values(
                        status=JobStatus.FAILED.value,
                        error_code="INTERRUPTED_ON_RESTART",
                        error_message="Job was interrupted when the backend process stopped.",
                        updated_at=_utc_now(),
                    )
                )
            return len(job_ids)


class PostgresFileStore:
    """PostgreSQL implementation of snapshot-scoped FileStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_many(self, files: Sequence[SourceFile]) -> None:
        if not files:
            return
        with session_scope(self._session_factory) as session:
            session.add_all(
                [
                    FileRow(
                        id=item.id,
                        snapshot_id=item.snapshot_id,
                        path=item.path,
                        content=item.content,
                        content_hash=item.content_hash,
                        language=item.language,
                        line_count=item.line_count,
                    )
                    for item in files
                ]
            )

    def get(self, snapshot_id: EntityId, file_id: EntityId) -> SourceFile | None:
        with session_scope(self._session_factory) as session:
            row = session.scalar(
                select(FileRow).where(
                    FileRow.snapshot_id == snapshot_id,
                    FileRow.id == file_id,
                )
            )
            return _row_to_file(row) if row is not None else None

    def get_by_path(self, snapshot_id: EntityId, path: str) -> SourceFile | None:
        with session_scope(self._session_factory) as session:
            row = session.scalar(
                select(FileRow).where(
                    FileRow.snapshot_id == snapshot_id,
                    FileRow.path == path,
                )
            )
            return _row_to_file(row) if row is not None else None

    def list_by_snapshot(
        self, snapshot_id: EntityId, limit: int, offset: int
    ) -> tuple[list[SourceFile], int]:
        _validate_pagination(limit, offset)
        with session_scope(self._session_factory) as session:
            total = int(
                session.scalar(
                    select(func.count())
                    .select_from(FileRow)
                    .where(FileRow.snapshot_id == snapshot_id)
                )
                or 0
            )
            rows = session.scalars(
                select(FileRow)
                .where(FileRow.snapshot_id == snapshot_id)
                .order_by(FileRow.path.asc())
                .limit(limit)
                .offset(offset)
            ).all()
            return [_row_to_file(row) for row in rows], total


class PostgresSymbolStore:
    """PostgreSQL implementation of SymbolStore enforcing snapshot isolation via FileRow."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_many(self, symbols: Sequence[Symbol], imports: Sequence[ImportRef]) -> None:
        if not symbols and not imports:
            return
        with session_scope(self._session_factory) as session:
            if symbols:
                session.add_all(
                    [
                        SymbolRow(
                            id=sym.id,
                            file_id=sym.file_id,
                            qualified_name=sym.qualified_name,
                            kind=sym.kind.value,
                            start_line=sym.start_line,
                            end_line=sym.end_line,
                            parent_id=sym.parent_id,
                        )
                        for sym in symbols
                    ]
                )
                # Flush symbols before imports so foreign keys settle cleanly.
                session.flush()
            if imports:
                session.add_all(
                    [
                        ImportRow(
                            id=imp.id or _new_entity_id(),
                            file_id=imp.file_id,
                            module=imp.module,
                            imported_name=imp.imported_name,
                            alias=imp.alias,
                            line=imp.line,
                        )
                        for imp in imports
                    ]
                )

    def get(self, snapshot_id: EntityId, symbol_id: EntityId) -> Symbol | None:
        with session_scope(self._session_factory) as session:
            row = session.scalar(
                select(SymbolRow)
                .join(FileRow, SymbolRow.file_id == FileRow.id)
                .where(
                    FileRow.snapshot_id == snapshot_id,
                    SymbolRow.id == symbol_id,
                )
            )
            return _row_to_symbol(row) if row is not None else None

    def list_by_snapshot(
        self,
        snapshot_id: EntityId,
        file_id: EntityId | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Symbol], int]:
        _validate_pagination(limit, offset)
        with session_scope(self._session_factory) as session:
            filters = [FileRow.snapshot_id == snapshot_id]
            if file_id is not None:
                filters.append(SymbolRow.file_id == file_id)

            total = int(
                session.scalar(
                    select(func.count())
                    .select_from(SymbolRow)
                    .join(FileRow, SymbolRow.file_id == FileRow.id)
                    .where(*filters)
                )
                or 0
            )
            rows = session.scalars(
                select(SymbolRow)
                .join(FileRow, SymbolRow.file_id == FileRow.id)
                .where(*filters)
                .order_by(
                    SymbolRow.file_id.asc(),
                    SymbolRow.start_line.asc(),
                    SymbolRow.end_line.asc(),
                    SymbolRow.qualified_name.asc(),
                    SymbolRow.id.asc(),
                )
                .limit(limit)
                .offset(offset)
            ).all()
            return [_row_to_symbol(row) for row in rows], total

    def list_imports_by_file(self, file_id: EntityId) -> list[ImportRef]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(ImportRow)
                .where(ImportRow.file_id == file_id)
                .order_by(ImportRow.line.asc(), ImportRow.module.asc(), ImportRow.id.asc())
            ).all()
            return [_row_to_import(row) for row in rows]


class PostgresGraphStore:
    """PostgreSQL implementation of GraphStore and GraphQuery with strict snapshot isolation."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_graph(self, snapshot_id: EntityId, graph: GraphResult) -> None:
        for node in graph.nodes:
            if node.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "GraphNode snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": node.snapshot_id},
                )
        for edge in graph.edges:
            if edge.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "Edge snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": edge.snapshot_id},
                )
        for ref in graph.unresolved:
            if ref.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "UnresolvedReference snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": ref.snapshot_id},
                )

        with session_scope(self._session_factory) as session:
            # Verify all referenced files belong to the same snapshot before writing edges.
            snapshot_file_ids = set(
                session.scalars(
                    select(FileRow.id).where(FileRow.snapshot_id == snapshot_id)
                ).all()
            )
            for node in graph.nodes:
                if node.file_id is not None and node.file_id not in snapshot_file_ids:
                    raise InvalidInputError(
                        "GraphNode file_id does not belong to target snapshot.",
                        details={"snapshot_id": snapshot_id, "file_id": node.file_id},
                    )
            for edge in graph.edges:
                if edge.evidence_file_id not in snapshot_file_ids:
                    raise InvalidInputError(
                        "GraphEdge evidence_file_id does not belong to target snapshot.",
                        details={"snapshot_id": snapshot_id, "file_id": edge.evidence_file_id},
                    )
            for ref in graph.unresolved:
                if ref.evidence_file_id not in snapshot_file_ids:
                    raise InvalidInputError(
                        "UnresolvedReference evidence_file_id does not belong to target snapshot.",
                        details={"snapshot_id": snapshot_id, "file_id": ref.evidence_file_id},
                    )

            session.add_all(
                [
                    GraphNodeRow(
                        id=node.id,
                        snapshot_id=node.snapshot_id,
                        file_id=node.file_id,
                        symbol_id=node.symbol_id,
                        kind=node.kind.value,
                        label=node.label,
                    )
                    for node in graph.nodes
                ]
            )
            session.flush()

            session.add_all(
                [
                    GraphEdgeRow(
                        id=edge.id,
                        snapshot_id=edge.snapshot_id,
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        kind=edge.kind.value,
                        confidence=edge.confidence,
                        evidence_file_id=edge.evidence_file_id,
                        evidence_line=edge.evidence_line,
                    )
                    for edge in graph.edges
                ]
            )
            session.add_all(
                [
                    UnresolvedReferenceRow(
                        id=ref.id,
                        snapshot_id=ref.snapshot_id,
                        evidence_file_id=ref.evidence_file_id,
                        evidence_line=ref.evidence_line,
                        target_name=ref.target_name,
                        kind=ref.kind.value,
                        reason=ref.reason,
                    )
                    for ref in graph.unresolved
                ]
            )

    def load_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        if depth < 1:
            raise InvalidInputError("Graph traversal depth must be >= 1.")
        if limit < 1:
            raise InvalidInputError("Graph traversal limit must be >= 1.")

        with session_scope(self._session_factory) as session:
            node_rows = session.scalars(
                select(GraphNodeRow)
                .where(GraphNodeRow.snapshot_id == snapshot_id)
                .order_by(GraphNodeRow.kind.asc(), GraphNodeRow.label.asc(), GraphNodeRow.id.asc())
            ).all()
            edge_stmt = (
                select(GraphEdgeRow)
                .where(GraphEdgeRow.snapshot_id == snapshot_id)
                .order_by(
                    GraphEdgeRow.kind.asc(),
                    GraphEdgeRow.source_id.asc(),
                    GraphEdgeRow.target_id.asc(),
                    GraphEdgeRow.evidence_line.asc(),
                    GraphEdgeRow.id.asc(),
                )
            )
            if kind is not None:
                edge_stmt = edge_stmt.where(GraphEdgeRow.kind == kind.value)
            edge_rows = session.scalars(edge_stmt).all()

            unresolved_stmt = (
                select(UnresolvedReferenceRow)
                .where(UnresolvedReferenceRow.snapshot_id == snapshot_id)
                .order_by(
                    UnresolvedReferenceRow.evidence_file_id.asc(),
                    UnresolvedReferenceRow.evidence_line.asc(),
                    UnresolvedReferenceRow.target_name.asc(),
                    UnresolvedReferenceRow.id.asc(),
                )
            )
            if kind is not None:
                unresolved_stmt = unresolved_stmt.where(UnresolvedReferenceRow.kind == kind.value)
            unresolved_rows = session.scalars(unresolved_stmt).all()

        nodes_by_id = {row.id: _row_to_graph_node(row) for row in node_rows}
        edges = [_row_to_edge(row) for row in edge_rows]
        unresolved = [_row_to_unresolved(row) for row in unresolved_rows]

        if node_id is None:
            selected_nodes = list(nodes_by_id.values())[:limit]
            selected_node_ids = {node.id for node in selected_nodes}
            selected_edges = [
                edge
                for edge in edges
                if edge.source_id in selected_node_ids and edge.target_id in selected_node_ids
            ][:limit]
            return GraphResult(
                nodes=selected_nodes,
                edges=selected_edges,
                unresolved=unresolved[:limit],
            )

        if node_id not in nodes_by_id:
            return GraphResult(nodes=[], edges=[], unresolved=[])

        # Bidirectional BFS traversal bounded by depth and limit.
        visited: set[str] = {node_id}
        ordered_node_ids: list[str] = [node_id]
        queue: deque[tuple[str, int]] = deque([(node_id, 0)])

        while queue and len(ordered_node_ids) < limit:
            current_id, current_depth = queue.popleft()
            if current_depth >= depth:
                continue
            neighbors: list[str] = []
            for edge in edges:
                if edge.source_id == current_id and edge.target_id not in visited:
                    neighbors.append(edge.target_id)
                elif edge.target_id == current_id and edge.source_id not in visited:
                    neighbors.append(edge.source_id)
            for neighbor_id in neighbors:
                if neighbor_id in visited or neighbor_id not in nodes_by_id:
                    continue
                visited.add(neighbor_id)
                ordered_node_ids.append(neighbor_id)
                if len(ordered_node_ids) >= limit:
                    break
                queue.append((neighbor_id, current_depth + 1))

        selected_set = set(ordered_node_ids)
        selected_nodes = [nodes_by_id[nid] for nid in ordered_node_ids]
        selected_edges = [
            edge
            for edge in edges
            if edge.source_id in selected_set and edge.target_id in selected_set
        ][:limit]
        root_file_id = nodes_by_id[node_id].file_id
        selected_unresolved = [
            ref
            for ref in unresolved
            if root_file_id is not None and ref.evidence_file_id == root_file_id
        ][:limit]
        return GraphResult(
            nodes=selected_nodes,
            edges=selected_edges,
            unresolved=selected_unresolved,
        )

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        """GraphQuery facade delegating to snapshot-isolated load_graph."""
        return self.load_graph(
            snapshot_id,
            node_id=node_id,
            depth=depth,
            kind=kind,
            limit=limit,
        )

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        """GraphQuery neighbor lookup strictly scoped to snapshot_id."""
        return self.load_graph(
            snapshot_id,
            node_id=node_id,
            depth=depth,
            kind=kind,
            limit=limit,
        )


class PostgresChunkStore:
    """PostgreSQL implementation of snapshot-scoped ChunkStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_many(self, chunks: Sequence[Chunk]) -> None:
        if not chunks:
            return
        with session_scope(self._session_factory) as session:
            session.add_all(
                [
                    ChunkRow(
                        id=chunk.id,
                        snapshot_id=chunk.snapshot_id,
                        file_id=chunk.file_id,
                        symbol_id=chunk.symbol_id,
                        start_line=chunk.start_line,
                        end_line=chunk.end_line,
                        text=chunk.text,
                        content_hash=chunk.content_hash,
                    )
                    for chunk in chunks
                ]
            )

    def get_many(self, snapshot_id: EntityId, chunk_ids: Sequence[EntityId]) -> list[Chunk]:
        if not chunk_ids:
            return []
        unique_ids = list(dict.fromkeys(chunk_ids))
        with session_scope(self._session_factory) as session:
            rows = session.execute(
                select(ChunkRow, FileRow.path)
                .join(FileRow, ChunkRow.file_id == FileRow.id)
                .where(
                    ChunkRow.snapshot_id == snapshot_id,
                    FileRow.snapshot_id == snapshot_id,
                    ChunkRow.id.in_(unique_ids),
                )
            ).all()
        by_id = {row.id: _row_to_chunk(row, path) for row, path in rows}
        return [by_id[cid] for cid in unique_ids if cid in by_id]

    def list_by_snapshot(
        self, snapshot_id: EntityId, file_id: EntityId | None = None
    ) -> list[Chunk]:
        with session_scope(self._session_factory) as session:
            stmt = (
                select(ChunkRow, FileRow.path)
                .join(FileRow, ChunkRow.file_id == FileRow.id)
                .where(
                    ChunkRow.snapshot_id == snapshot_id,
                    FileRow.snapshot_id == snapshot_id,
                )
            )
            if file_id is not None:
                stmt = stmt.where(ChunkRow.file_id == file_id)
            rows = session.execute(
                stmt.order_by(
                    FileRow.path.asc(),
                    ChunkRow.start_line.asc(),
                    ChunkRow.end_line.asc(),
                    ChunkRow.id.asc(),
                )
            ).all()
            return [_row_to_chunk(row, path) for row, path in rows]


class PostgresSummaryStore:
    """PostgreSQL implementation of snapshot-scoped SummaryStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save(self, summary: SummaryRecord) -> SummaryRecord:
        evidence_payload: list[dict[str, Any]] = [
            ev.model_dump(mode="json") for ev in summary.evidence
        ]
        with session_scope(self._session_factory) as session:
            existing = session.scalar(
                select(SummaryRow).where(
                    SummaryRow.snapshot_id == summary.snapshot_id,
                    SummaryRow.scope_kind == summary.scope_kind.value,
                    SummaryRow.scope_id == summary.scope_id,
                )
            )
            if existing is not None:
                existing.markdown = summary.markdown
                existing.evidence = evidence_payload
                existing.model = summary.model
                existing.created_at = _as_utc(summary.created_at)
                session.flush()
                return _row_to_summary(existing)

            row = SummaryRow(
                id=summary.id,
                snapshot_id=summary.snapshot_id,
                scope_kind=summary.scope_kind.value,
                scope_id=summary.scope_id,
                markdown=summary.markdown,
                evidence=evidence_payload,
                model=summary.model,
                created_at=_as_utc(summary.created_at),
            )
            session.add(row)
            session.flush()
            return _row_to_summary(row)

    def get(
        self,
        snapshot_id: EntityId,
        scope_kind: SummaryScopeKind,
        scope_id: str,
    ) -> SummaryRecord | None:
        with session_scope(self._session_factory) as session:
            row = session.scalar(
                select(SummaryRow).where(
                    SummaryRow.snapshot_id == snapshot_id,
                    SummaryRow.scope_kind == scope_kind.value,
                    SummaryRow.scope_id == scope_id,
                )
            )
            return _row_to_summary(row) if row is not None else None

    def list_by_snapshot(self, snapshot_id: EntityId) -> list[SummaryRecord]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(SummaryRow)
                .where(SummaryRow.snapshot_id == snapshot_id)
                .order_by(SummaryRow.scope_kind.asc(), SummaryRow.scope_id.asc())
            ).all()
            return [_row_to_summary(row) for row in rows]


class PostgresReportStore:
    """PostgreSQL implementation of snapshot-scoped ReportStore."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save(self, report: Report) -> Report:
        with session_scope(self._session_factory) as session:
            existing = session.get(ReportRow, report.id)
            if existing is not None:
                existing.status = report.status.value
                existing.markdown = report.markdown
                existing.model = report.model
                existing.created_at = _as_utc(report.created_at)
                session.flush()
                return _row_to_report(existing)

            row = ReportRow(
                id=report.id,
                snapshot_id=report.snapshot_id,
                status=report.status.value,
                markdown=report.markdown,
                model=report.model,
                created_at=_as_utc(report.created_at),
            )
            session.add(row)
            session.flush()
            return _row_to_report(row)

    def get_latest(self, snapshot_id: EntityId) -> Report | None:
        with session_scope(self._session_factory) as session:
            row = session.scalar(
                select(ReportRow)
                .where(ReportRow.snapshot_id == snapshot_id)
                .order_by(ReportRow.created_at.desc(), ReportRow.id.desc())
                .limit(1)
            )
            return _row_to_report(row) if row is not None else None


class PostgresStorageBundle:
    """Cohesive container wiring all authoritative PostgreSQL storage adapters and atomic ops."""

    def __init__(
        self,
        *,
        engine: Engine | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        if session_factory is None:
            if engine is None:
                raise InvalidInputError(
                    "PostgresStorageBundle requires either an Engine or sessionmaker."
                )
            session_factory = create_session_factory(engine)
        self.engine = engine
        self.session_factory = session_factory
        self.repositories = PostgresRepositoryStore(session_factory)
        self.snapshots = PostgresSnapshotStore(session_factory)
        self.jobs = PostgresJobStore(session_factory)
        self.files = PostgresFileStore(session_factory)
        self.symbols = PostgresSymbolStore(session_factory)
        self.graphs = PostgresGraphStore(session_factory)
        self.chunks = PostgresChunkStore(session_factory)
        self.summaries = PostgresSummaryStore(session_factory)
        self.reports = PostgresReportStore(session_factory)

    def prepare_repository_deletion(self, repo_id: EntityId) -> list[EntityId]:
        """Atomically clear active_snapshot_id, mark snapshots DELETING, and return IDs."""
        with session_scope(self.session_factory) as session:
            repo_row = session.get(RepositoryRow, repo_id)
            if repo_row is None:
                raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

            repo_row.active_snapshot_id = None
            snapshot_ids = list(
                session.scalars(
                    select(SnapshotRow.id)
                    .where(SnapshotRow.repo_id == repo_id)
                    .order_by(SnapshotRow.created_at.asc(), SnapshotRow.id.asc())
                ).all()
            )
            if snapshot_ids:
                session.execute(
                    update(SnapshotRow)
                    .where(SnapshotRow.repo_id == repo_id)
                    .values(status=SnapshotStatus.DELETING.value)
                )
            return snapshot_ids

    def complete_repository_deletion(self, repo_id: EntityId, job_id: EntityId) -> Job:
        """Delete the repository and mark its DELETE job SUCCEEDED in one transaction."""
        with session_scope(self.session_factory) as session:
            job_row = session.get(JobRow, job_id)
            if job_row is None:
                raise NotFoundError("Deletion job not found.", details={"job_id": job_id})

            session.execute(
                update(JobRow)
                .where(JobRow.id == job_id)
                .values(
                    status=JobStatus.SUCCEEDED.value,
                    stage=JobStage.DELETING.value,
                    progress=1.0,
                    error_code=None,
                    error_message=None,
                    updated_at=_utc_now(),
                )
            )
            session.execute(
                update(RepositoryRow)
                .where(RepositoryRow.id == repo_id)
                .values(active_snapshot_id=None)
            )
            session.execute(delete(RepositoryRow).where(RepositoryRow.id == repo_id))
            session.flush()

            refreshed = session.get(JobRow, job_id, populate_existing=True)
            if refreshed is None:  # pragma: no cover - guarded by ON DELETE SET NULL
                raise NotFoundError(
                    "Deletion job missing after completion.", details={"job_id": job_id}
                )
            return _row_to_job(refreshed)

    def fail_incomplete_states_on_startup(self) -> tuple[int, list[EntityId], int]:
        """Mark interrupted jobs and incomplete staging/deleting snapshots FAILED atomically."""
        with session_scope(self.session_factory) as session:
            now = _utc_now()
            interrupted_job_ids = list(
                session.scalars(
                    select(JobRow.id).where(
                        JobRow.status.in_((JobStatus.QUEUED.value, JobStatus.RUNNING.value))
                    )
                ).all()
            )
            if interrupted_job_ids:
                session.execute(
                    update(JobRow)
                    .where(JobRow.id.in_(interrupted_job_ids))
                    .values(
                        status=JobStatus.FAILED.value,
                        error_code="INTERRUPTED_ON_RESTART",
                        error_message="Job was interrupted when the backend process stopped.",
                        updated_at=now,
                    )
                )

            staging_ids = list(
                session.scalars(
                    select(SnapshotRow.id).where(
                        SnapshotRow.status == SnapshotStatus.STAGING.value
                    )
                ).all()
            )
            if staging_ids:
                session.execute(
                    update(SnapshotRow)
                    .where(SnapshotRow.id.in_(staging_ids))
                    .values(status=SnapshotStatus.FAILED.value)
                )

            deleting_ids = list(
                session.scalars(
                    select(SnapshotRow.id).where(
                        SnapshotRow.status == SnapshotStatus.DELETING.value
                    )
                ).all()
            )
            if deleting_ids:
                session.execute(
                    update(SnapshotRow)
                    .where(SnapshotRow.id.in_(deleting_ids))
                    .values(status=SnapshotStatus.FAILED.value)
                )

            return len(interrupted_job_ids), staging_ids, len(deleting_ids)

    def list_ready_active_snapshot_ids(self) -> list[EntityId]:
        """Return all active READY snapshot IDs ordered deterministically."""
        with session_scope(self.session_factory) as session:
            rows = session.scalars(
                select(SnapshotRow.id)
                .join(RepositoryRow, RepositoryRow.active_snapshot_id == SnapshotRow.id)
                .where(SnapshotRow.status == SnapshotStatus.READY.value)
                .order_by(SnapshotRow.created_at.desc(), SnapshotRow.id.asc())
            ).all()
            return list(rows)
