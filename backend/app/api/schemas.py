"""Frozen HTTP JSON (snake_case) API DTOs and OpenAPI examples for /api/v1."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.contracts.models import (
    EdgeKind,
    EntityId,
    GraphNodeKind,
    JobKind,
    JobStage,
    JobStatus,
    LineNumber,
    RelativePosixPath,
    RepoInput,
    ReportStatus,
    RepoSourceKind,
    RetrievalMethod,
    SearchFilters,
    SnapshotStatus,
    SymbolKind,
    UtcDatetime,
)

API_V1_PREFIX = "/api/v1"
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200
DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 20
MAX_CHAT_HISTORY_LENGTH = 20


class ApiSchemaModel(BaseModel):
    """Base schema for frozen HTTP DTOs (strict extra rejection)."""

    model_config = ConfigDict(extra="forbid")


class DependencyState(StrEnum):
    READY = "ready"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


class HealthDependencies(ApiSchemaModel):
    database: DependencyState
    vector_store: DependencyState
    llm_provider: DependencyState


class HealthResponse(ApiSchemaModel):
    """Response DTO for GET /api/v1/health."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "status": "degraded",
                "version": "0.1.0",
                "environment": "development",
                "dependencies": {
                    "database": "not_configured",
                    "vector_store": "not_configured",
                    "llm_provider": "not_configured",
                },
            }
        },
    )

    status: Literal["ok", "degraded"]
    version: str
    environment: str
    dependencies: HealthDependencies


class ErrorDetail(ApiSchemaModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(ApiSchemaModel):
    """Standardized error envelope `{error: {code, message, details}}`."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "error": {
                    "code": "invalid_input",
                    "message": "Repository path must stay inside configured local roots.",
                    "details": {"field": "location"},
                }
            }
        },
    )

    error: ErrorDetail


class PaginatedResponse[T](ApiSchemaModel):
    """Standardized limit/offset pagination envelope."""

    items: list[T]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=MAX_PAGE_LIMIT)
    offset: int = Field(ge=0)


class CreateRepositoryRequest(ApiSchemaModel):
    """Request DTO for POST /api/v1/repositories."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "source": {"kind": "local", "location": "sample-python-repo"},
                "allow_external_llm": False,
            }
        },
    )

    source: RepoInput
    allow_external_llm: bool = False


class RepositoryJobAcceptedResponse(ApiSchemaModel):
    """202 Accepted response for repository submit, reindex, and delete actions."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "repo_id": "11111111-1111-4111-8111-111111111111",
                "snapshot_id": "22222222-2222-4222-8222-222222222222",
                "job_id": "33333333-3333-4333-8333-333333333333",
            }
        },
    )

    repo_id: EntityId
    snapshot_id: EntityId | None = None
    job_id: EntityId


class RepositorySummaryResponse(ApiSchemaModel):
    id: EntityId
    name: str
    source_kind: RepoSourceKind
    source_location: str
    allow_external_llm: bool
    active_snapshot_id: EntityId | None = None
    created_at: UtcDatetime


class SnapshotSummaryResponse(ApiSchemaModel):
    id: EntityId
    repo_id: EntityId
    revision: str
    status: SnapshotStatus
    parser_version: str
    embedding_model: str
    embedding_model_revision: str = ""
    embedding_dimension: int = Field(ge=1)
    embedding_normalize: bool = True
    created_at: UtcDatetime


class RepositoryDetailResponse(RepositorySummaryResponse):
    active_snapshot: SnapshotSummaryResponse | None = None


class JobStatusResponse(ApiSchemaModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "id": "33333333-3333-4333-8333-333333333333",
                "repo_id": "11111111-1111-4111-8111-111111111111",
                "snapshot_id": "22222222-2222-4222-8222-222222222222",
                "kind": "ingest",
                "status": "running",
                "stage": "parsing",
                "progress": 0.45,
                "error_code": None,
                "error_message": None,
                "created_at": "2026-11-30T10:00:00Z",
                "updated_at": "2026-11-30T10:00:05Z",
            }
        },
    )

    id: EntityId
    repo_id: EntityId | None = None
    snapshot_id: EntityId | None = None
    kind: JobKind
    status: JobStatus
    stage: JobStage
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    error_code: str | None = None
    error_message: str | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime


class FileSummaryResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    path: RelativePosixPath
    content_hash: str
    language: str
    line_count: int = Field(ge=0)


class FileContentResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    path: RelativePosixPath
    language: str
    line_count: int = Field(ge=0)
    start_line: LineNumber
    end_line: LineNumber
    content: str

    @model_validator(mode="after")
    def _validate_span(self) -> FileContentResponse:
        if self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line.")
        return self


class SymbolResponse(ApiSchemaModel):
    id: EntityId
    file_id: EntityId
    qualified_name: str
    kind: SymbolKind
    start_line: LineNumber
    end_line: LineNumber
    parent_id: EntityId | None = None


class GraphNodeResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    file_id: EntityId | None = None
    symbol_id: EntityId | None = None
    kind: GraphNodeKind
    label: str


class GraphEdgeResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    source_id: EntityId
    target_id: EntityId
    kind: EdgeKind
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_file_id: EntityId
    evidence_line: LineNumber


class UnresolvedReferenceResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    evidence_file_id: EntityId
    evidence_line: LineNumber
    target_name: str
    kind: EdgeKind
    reason: str


class GraphResponse(ApiSchemaModel):
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]
    unresolved: list[UnresolvedReferenceResponse]


class SearchRequest(ApiSchemaModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "query": "verify authentication token",
                "limit": 10,
                "filters": {"language": "python", "path_prefix": "app/auth/"},
            }
        },
    )

    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=DEFAULT_SEARCH_LIMIT, ge=1, le=MAX_SEARCH_LIMIT)
    filters: SearchFilters | None = None


class ChunkResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    file_id: EntityId
    path: RelativePosixPath
    start_line: LineNumber
    end_line: LineNumber
    text: str
    symbol_id: EntityId | None = None
    content_hash: str


class SearchHitResponse(ApiSchemaModel):
    chunk: ChunkResponse
    score: float
    retrieval_method: RetrievalMethod


class SearchResponse(ApiSchemaModel):
    hits: list[SearchHitResponse]


class ChatMessageDTO(ApiSchemaModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(ApiSchemaModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question": "Where is authentication implemented?",
                "history": [],
            }
        },
    )

    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessageDTO] = Field(default_factory=list, max_length=MAX_CHAT_HISTORY_LENGTH)


class CitationResponse(ApiSchemaModel):
    file_id: EntityId
    path: RelativePosixPath
    start_line: LineNumber
    end_line: LineNumber
    chunk_id: EntityId


class ChatResponse(ApiSchemaModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "text": "Authentication is verified in `verify_token`.",
                "citations": [
                    {
                        "file_id": "44444444-4444-4444-8444-444444444444",
                        "path": "app/auth/tokens.py",
                        "start_line": 12,
                        "end_line": 28,
                        "chunk_id": "55555555-5555-4555-8555-555555555555",
                    }
                ],
                "insufficient_evidence": False,
                "warnings": [],
            }
        },
    )

    text: str
    citations: list[CitationResponse]
    insufficient_evidence: bool
    warnings: list[str] = Field(default_factory=list)


class ReportResponse(ApiSchemaModel):
    id: EntityId
    snapshot_id: EntityId
    status: ReportStatus
    markdown: str | None = None
    model: str | None = None
    created_at: UtcDatetime
