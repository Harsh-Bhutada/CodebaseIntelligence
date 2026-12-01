"""Thin FastAPI routes for snapshot browsing, graph queries, search, chat, and reports."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import (
    get_analysis_service,
    get_orchestrator,
    get_retriever,
    get_storage,
    get_summary_service,
)
from app.api.schemas import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ChatRequest,
    ChatResponse,
    ChunkResponse,
    CitationResponse,
    FileContentResponse,
    FileSummaryResponse,
    GraphEdgeResponse,
    GraphNodeResponse,
    GraphResponse,
    PaginatedResponse,
    ReportResponse,
    RepositoryJobAcceptedResponse,
    SearchHitResponse,
    SearchRequest,
    SearchResponse,
    SymbolResponse,
    UnresolvedReferenceResponse,
)
from app.contracts.models import (
    EdgeKind,
    EntityId,
    GraphNodeKind,
    LLMMessage,
    LLMMessageRole,
    Snapshot,
    SnapshotStatus,
)
from app.core.errors import InvalidInputError, NotFoundError, SnapshotNotReadyError
from app.intelligence.orchestrator import ToolCallingOrchestrator
from app.intelligence.reporter import HierarchicalSummaryService
from app.services.analysis_lifecycle import PostgresAnalysisService
from app.services.snapshot_retriever import SnapshotAwareRetriever
from app.storage.postgres import PostgresStorageBundle

router = APIRouter(prefix="/snapshots/{snapshot_id}", tags=["snapshots"])


def _require_ready_snapshot(storage: PostgresStorageBundle, snapshot_id: EntityId) -> Snapshot:
    """Validate snapshot existence, READY status, and surviving parent repository."""
    snapshot = storage.snapshots.get(snapshot_id)
    if snapshot is None:
        raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
    if snapshot.status != SnapshotStatus.READY:
        raise SnapshotNotReadyError(
            "Snapshot is not ready for querying.",
            details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
        )
    repo = storage.repositories.get(snapshot.repo_id)
    if repo is None:
        raise NotFoundError("Repository not found.", details={"repo_id": snapshot.repo_id})
    return snapshot


@router.get(
    "/files",
    response_model=PaginatedResponse[FileSummaryResponse],
    summary="List indexed source file metadata for a READY snapshot",
)
def list_snapshot_files(
    snapshot_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[FileSummaryResponse]:
    """Return deterministically sorted file metadata scoped to snapshot_id."""
    _require_ready_snapshot(storage, snapshot_id)
    items, total = storage.files.list_by_snapshot(snapshot_id, limit=limit, offset=offset)
    return PaginatedResponse[FileSummaryResponse](
        items=[
            FileSummaryResponse(
                id=item.id,
                snapshot_id=item.snapshot_id,
                path=item.path,
                content_hash=item.content_hash,
                language=item.language,
                line_count=item.line_count,
            )
            for item in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/files/{file_id}",
    response_model=FileContentResponse,
    summary="Retrieve full file content or an inclusive 1-based line slice",
)
def get_snapshot_file_content(
    snapshot_id: EntityId,
    file_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
) -> FileContentResponse:
    """Return authoritative source lines strictly within the requested snapshot."""
    _require_ready_snapshot(storage, snapshot_id)
    source_file = storage.files.get(snapshot_id, file_id)
    if source_file is None:
        raise NotFoundError(
            "Source file not found in snapshot.",
            details={"snapshot_id": snapshot_id, "file_id": file_id},
        )

    lines = source_file.content.splitlines()
    total_lines = len(lines) if source_file.content else 0

    if total_lines == 0:
        if start_line is not None and start_line > 1:
            raise InvalidInputError(
                "Requested start_line exceeds file line count.",
                details={"start_line": start_line, "line_count": 0},
            )
        if start_line is not None and end_line is not None and end_line < start_line:
            raise InvalidInputError("end_line must be >= start_line.")
        return FileContentResponse(
            id=source_file.id,
            snapshot_id=source_file.snapshot_id,
            path=source_file.path,
            language=source_file.language,
            line_count=0,
            start_line=1,
            end_line=1,
            content="",
        )

    eff_start = start_line or 1
    if eff_start > total_lines:
        raise InvalidInputError(
            "Requested start_line exceeds file line count.",
            details={"start_line": eff_start, "line_count": total_lines},
        )
    eff_end = min(end_line, total_lines) if end_line is not None else total_lines
    if eff_end < eff_start:
        raise InvalidInputError(
            "end_line must be >= start_line.",
            details={"start_line": eff_start, "end_line": eff_end},
        )

    return FileContentResponse(
        id=source_file.id,
        snapshot_id=source_file.snapshot_id,
        path=source_file.path,
        language=source_file.language,
        line_count=source_file.line_count,
        start_line=eff_start,
        end_line=eff_end,
        content="\n".join(lines[eff_start - 1 : eff_end]),
    )


@router.get(
    "/symbols",
    response_model=PaginatedResponse[SymbolResponse],
    summary="List AST symbols in a snapshot with optional file_id filter",
)
def list_snapshot_symbols(
    snapshot_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
    file_id: Annotated[EntityId | None, Query()] = None,
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[SymbolResponse]:
    """Return AST symbols isolated to snapshot_id, rejecting cross-snapshot file IDs."""
    _require_ready_snapshot(storage, snapshot_id)
    if file_id is not None and storage.files.get(snapshot_id, file_id) is None:
        raise NotFoundError(
            "File not found in snapshot.",
            details={"snapshot_id": snapshot_id, "file_id": file_id},
        )

    items, total = storage.symbols.list_by_snapshot(
        snapshot_id, file_id=file_id, limit=limit, offset=offset
    )
    return PaginatedResponse[SymbolResponse](
        items=[
            SymbolResponse(
                id=sym.id,
                file_id=sym.file_id,
                qualified_name=sym.qualified_name,
                kind=sym.kind,
                start_line=sym.start_line,
                end_line=sym.end_line,
                parent_id=sym.parent_id,
            )
            for sym in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/graph",
    response_model=GraphResponse,
    summary="Retrieve bounded dependency and call graph subgraph for a snapshot",
)
def get_snapshot_graph(
    snapshot_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
    node_id: Annotated[EntityId | None, Query()] = None,
    depth: int = Query(default=1, ge=1, le=5),
    kind: Annotated[EdgeKind | GraphNodeKind | None, Query()] = None,
    limit: int = Query(default=100, ge=1, le=MAX_PAGE_LIMIT),
) -> GraphResponse:
    """Query snapshot-isolated graph supporting edge-kind or node-kind filtering cleanly."""
    _require_ready_snapshot(storage, snapshot_id)
    edge_kind = kind if isinstance(kind, EdgeKind) else None
    node_kind = kind if isinstance(kind, GraphNodeKind) else None

    result = storage.graphs.get_graph(
        snapshot_id,
        node_id=node_id,
        depth=depth,
        kind=edge_kind,
        limit=MAX_PAGE_LIMIT if node_kind is not None else limit,
    )

    nodes = result.nodes
    edges = result.edges
    if node_kind is not None:
        nodes = [node for node in nodes if node.kind == node_kind][:limit]
        allowed_ids = {node.id for node in nodes}
        edges = [
            edge
            for edge in edges
            if edge.source_id in allowed_ids and edge.target_id in allowed_ids
        ][:limit]

    return GraphResponse(
        nodes=[
            GraphNodeResponse(
                id=node.id,
                snapshot_id=node.snapshot_id,
                file_id=node.file_id,
                symbol_id=node.symbol_id,
                kind=node.kind,
                label=node.label,
            )
            for node in nodes
        ],
        edges=[
            GraphEdgeResponse(
                id=edge.id,
                snapshot_id=edge.snapshot_id,
                source_id=edge.source_id,
                target_id=edge.target_id,
                kind=edge.kind,
                confidence=edge.confidence,
                evidence_file_id=edge.evidence_file_id,
                evidence_line=edge.evidence_line,
            )
            for edge in edges
        ],
        unresolved=[
            UnresolvedReferenceResponse(
                id=ref.id,
                snapshot_id=ref.snapshot_id,
                evidence_file_id=ref.evidence_file_id,
                evidence_line=ref.evidence_line,
                target_name=ref.target_name,
                kind=ref.kind,
                reason=ref.reason,
            )
            for ref in result.unresolved[:limit]
        ],
    )


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="Execute snapshot-isolated hybrid search with optional filters",
)
def search_snapshot(
    snapshot_id: EntityId,
    payload: SearchRequest,
    retriever: Annotated[SnapshotAwareRetriever, Depends(get_retriever)],
) -> SearchResponse:
    """Run SnapshotAwareRetriever (hybrid vector + lazy-rebuilt BM25 + graph expansion)."""
    hits = retriever.search(
        snapshot_id,
        payload.query,
        limit=payload.limit,
        filters=payload.filters,
    )
    return SearchResponse(
        hits=[
            SearchHitResponse(
                chunk=ChunkResponse(
                    id=hit.chunk.id,
                    snapshot_id=hit.chunk.snapshot_id,
                    file_id=hit.chunk.file_id,
                    path=hit.chunk.path,
                    start_line=hit.chunk.start_line,
                    end_line=hit.chunk.end_line,
                    text=hit.chunk.text,
                    symbol_id=hit.chunk.symbol_id,
                    content_hash=hit.chunk.content_hash,
                ),
                score=hit.score,
                retrieval_method=hit.retrieval_method,
            )
            for hit in hits
        ]
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Answer a codebase question using bounded tool-calling orchestration",
)
def chat_snapshot(
    snapshot_id: EntityId,
    payload: ChatRequest,
    orchestrator: Annotated[ToolCallingOrchestrator, Depends(get_orchestrator)],
) -> ChatResponse:
    """Invoke ToolCallingOrchestrator with repository consent, budgets, and span validation."""
    history = [
        LLMMessage(
            role=LLMMessageRole.USER if msg.role == "user" else LLMMessageRole.ASSISTANT,
            content=msg.content,
        )
        for msg in payload.history
    ]
    answer = orchestrator.answer(snapshot_id, payload.question, history=history)
    return ChatResponse(
        text=answer.text,
        citations=[
            CitationResponse(
                file_id=cite.file_id,
                path=cite.path,
                start_line=cite.start_line,
                end_line=cite.end_line,
                chunk_id=cite.chunk_id,
            )
            for cite in answer.citations
        ],
        insufficient_evidence=answer.insufficient_evidence,
        warnings=answer.warnings,
    )


@router.get(
    "/report",
    response_model=ReportResponse,
    summary="Retrieve the latest persisted architecture report for a READY snapshot",
)
def get_snapshot_report(
    snapshot_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
) -> ReportResponse:
    """Return latest persisted Report or raise 404 when no report exists yet."""
    _require_ready_snapshot(storage, snapshot_id)
    report = storage.reports.get_latest(snapshot_id)
    if report is None:
        raise NotFoundError(
            "No architecture report found for this snapshot.",
            details={"snapshot_id": snapshot_id},
        )
    return ReportResponse(
        id=report.id,
        snapshot_id=report.snapshot_id,
        status=report.status,
        markdown=report.markdown,
        model=report.model,
        created_at=report.created_at,
    )


@router.post(
    "/report",
    status_code=202,
    response_model=RepositoryJobAcceptedResponse,
    summary="Queue background hierarchical summary and Markdown report generation",
)
def generate_snapshot_report(
    snapshot_id: EntityId,
    analysis_service: Annotated[PostgresAnalysisService, Depends(get_analysis_service)],
    summary_service: Annotated[HierarchicalSummaryService, Depends(get_summary_service)],
) -> RepositoryJobAcceptedResponse:
    """Queue a bounded background report job respecting repository external LLM consent."""
    job = analysis_service.submit_report(snapshot_id, summary_service)
    if job.repo_id is None:
        raise NotFoundError("Repository identifier missing from queued report job.")
    return RepositoryJobAcceptedResponse(
        repo_id=job.repo_id,
        snapshot_id=job.snapshot_id,
        job_id=job.id,
    )
