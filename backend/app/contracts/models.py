"""Frozen Pydantic v2 domain models, value types, and enums for Phase 00."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def new_entity_id() -> str:
    """Generate a canonical lowercase UUIDv4 string identifier."""
    return str(uuid.uuid4())


def _validate_uuid_str(value: str) -> str:
    """Validate and normalize a UUID string identifier."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Entity ID must be a non-empty UUID string.")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise ValueError(f"Invalid UUID string: {value!r}") from exc
    return str(parsed)


def _ensure_utc_datetime(value: datetime) -> datetime:
    """Ensure timestamps are timezone-aware and normalized to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware (UTC).")
    return value.astimezone(UTC)


def _validate_relative_posix_path(value: str) -> str:
    """Enforce normalized relative POSIX paths without traversal or machine prefixes."""
    if not value or "\x00" in value:
        raise ValueError("Path must be a non-empty string without null bytes.")
    if "\\" in value or value.startswith("/"):
        raise ValueError(f"Path must be relative POSIX without leading slash: {value!r}")
    if len(value) >= 2 and value[1] == ":" and value[0].isalpha():
        raise ValueError(f"Drive-letter paths are forbidden: {value!r}")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Path contains invalid segment: {value!r}")
    return value


EntityId = Annotated[str, AfterValidator(_validate_uuid_str)]
UtcDatetime = Annotated[datetime, AfterValidator(_ensure_utc_datetime)]
RelativePosixPath = Annotated[str, AfterValidator(_validate_relative_posix_path)]
LineNumber = Annotated[int, Field(ge=1)]


class FrozenContractModel(BaseModel):
    """Base class for frozen domain contracts."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class RepoSourceKind(StrEnum):
    LOCAL = "local"
    GITHUB = "github"


class SnapshotStatus(StrEnum):
    STAGING = "staging"
    READY = "ready"
    FAILED = "failed"
    DELETING = "deleting"


class JobKind(StrEnum):
    INGEST = "ingest"
    REINDEX = "reindex"
    DELETE = "delete"
    REPORT = "report"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobStage(StrEnum):
    QUEUED = "queued"
    VALIDATING = "validating"
    FETCHING = "fetching"
    PARSING = "parsing"
    GRAPHING = "graphing"
    EMBEDDING = "embedding"
    FINALIZING = "finalizing"
    REPORTING = "reporting"
    DELETING = "deleting"


class SymbolKind(StrEnum):
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    ASYNC_FUNCTION = "async_function"
    ASYNC_METHOD = "async_method"
    VARIABLE = "variable"


class GraphNodeKind(StrEnum):
    FILE = "file"
    MODULE = "module"
    SYMBOL = "symbol"


class EdgeKind(StrEnum):
    IMPORTS = "imports"
    DEFINES = "defines"
    CALLS = "calls"
    INHERITS = "inherits"


class RetrievalMethod(StrEnum):
    VECTOR = "vector"
    KEYWORD = "keyword"
    HYBRID = "hybrid"
    GRAPH_EXPANSION = "graph_expansion"


class SummaryScopeKind(StrEnum):
    FILE = "file"
    MODULE = "module"
    REPOSITORY = "repository"


class ReportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class LLMMessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class LLMFinishReason(StrEnum):
    STOP = "stop"
    TOOL_CALLS = "tool_calls"
    LENGTH = "length"
    ERROR = "error"


class AllowedToolName(StrEnum):
    SEARCH_CODE = "search_code"
    GET_FILE = "get_file"
    GET_SYMBOL = "get_symbol"
    GET_DEPENDENCIES = "get_dependencies"
    GET_CALL_GRAPH = "get_call_graph"
    GET_MODULE_SUMMARY = "get_module_summary"


class EmbeddingConfigMetadata(FrozenContractModel):
    """Embedding model identity recorded per snapshot and vector index."""

    model: str = Field(min_length=1)
    revision: str = ""
    dimension: int = Field(ge=1)
    normalize: bool = True


class RepoInput(FrozenContractModel):
    """Input descriptor for submitting a local root or public GitHub repository."""

    kind: RepoSourceKind
    location: str = Field(min_length=1, max_length=1024)

    @model_validator(mode="after")
    def _validate_location(self) -> RepoInput:
        loc = self.location.strip()
        if not loc or "\x00" in loc:
            raise ValueError("Repository location must be a non-empty string.")
        if self.kind == RepoSourceKind.GITHUB:
            parsed = urlparse(loc)
            if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
                raise ValueError("GitHub source must use a public https://github.com/ URL.")
            segments = [seg for seg in parsed.path.split("/") if seg]
            if len(segments) < 2:
                raise ValueError("GitHub URL must include owner and repository name.")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("GitHub URL must not contain credentials, queries, or fragments.")
        else:
            if ".." in loc.replace("\\", "/").split("/"):
                raise ValueError("Local repository location must not contain '..' traversal.")
        return self


class FileCandidate(FrozenContractModel):
    """Normalized file candidate emitted by a RepositoryReader before ID assignment."""

    path: RelativePosixPath
    content: str
    content_hash: str = Field(min_length=1)
    language: str = Field(min_length=1)
    line_count: int = Field(ge=0)


class Repository(FrozenContractModel):
    """Authoritative repository entity."""

    id: EntityId
    name: str = Field(min_length=1, max_length=255)
    source_kind: RepoSourceKind
    source_location: str = Field(min_length=1, max_length=1024)
    allow_external_llm: bool = False
    active_snapshot_id: EntityId | None = None
    created_at: UtcDatetime


class Snapshot(FrozenContractModel):
    """Immutable point-in-time snapshot of an analyzed repository."""

    id: EntityId
    repo_id: EntityId
    revision: str = Field(min_length=1, max_length=255)
    status: SnapshotStatus
    parser_version: str = Field(min_length=1, max_length=64)
    embedding_model: str = Field(min_length=1, max_length=255)
    embedding_model_revision: str = Field(default="", max_length=255)
    embedding_dimension: int = Field(ge=1)
    embedding_normalize: bool = True
    created_at: UtcDatetime


class Job(FrozenContractModel):
    """Background analysis, reindex, deletion, or report job state."""

    id: EntityId
    repo_id: EntityId | None = None
    snapshot_id: EntityId | None = None
    kind: JobKind
    status: JobStatus
    stage: JobStage
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=2000)
    created_at: UtcDatetime
    updated_at: UtcDatetime


class SourceFile(FrozenContractModel):
    """Persisted normalized source file belonging to a single snapshot."""

    id: EntityId
    snapshot_id: EntityId
    path: RelativePosixPath
    content: str
    content_hash: str = Field(min_length=1, max_length=128)
    language: str = Field(min_length=1, max_length=64)
    line_count: int = Field(ge=0)


class Symbol(FrozenContractModel):
    """Extracted AST symbol with 1-based inclusive line span."""

    id: EntityId
    file_id: EntityId
    qualified_name: str = Field(min_length=1, max_length=512)
    kind: SymbolKind
    start_line: LineNumber
    end_line: LineNumber
    parent_id: EntityId | None = None

    @model_validator(mode="after")
    def _validate_span(self) -> Symbol:
        if self.end_line < self.start_line:
            raise ValueError("Symbol end_line must be >= start_line.")
        return self


class ImportRef(FrozenContractModel):
    """Extracted import reference within a source file."""

    id: EntityId | None = None
    file_id: EntityId
    module: str = Field(min_length=1, max_length=512)
    imported_name: str | None = Field(default=None, max_length=255)
    alias: str | None = Field(default=None, max_length=255)
    line: LineNumber


class ParseDiagnostic(FrozenContractModel):
    """Non-fatal parse warning or error captured deterministically."""

    file_id: EntityId
    path: RelativePosixPath
    line: LineNumber | None = None
    message: str = Field(min_length=1)
    severity: Literal["warning", "error"] = "warning"


class ParseResult(FrozenContractModel):
    """Result of parsing a single SourceFile."""

    symbols: list[Symbol] = Field(default_factory=list)
    imports: list[ImportRef] = Field(default_factory=list)
    diagnostics: list[ParseDiagnostic] = Field(default_factory=list)


class GraphNode(FrozenContractModel):
    """Node in the snapshot dependency and call graph."""

    id: EntityId
    snapshot_id: EntityId
    file_id: EntityId | None = None
    symbol_id: EntityId | None = None
    kind: GraphNodeKind
    label: str = Field(min_length=1, max_length=512)


class Edge(FrozenContractModel):
    """Typed, evidence-backed directed edge between two GraphNodes."""

    id: EntityId
    snapshot_id: EntityId
    source_id: EntityId
    target_id: EntityId
    kind: EdgeKind
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_file_id: EntityId
    evidence_line: LineNumber


class UnresolvedReference(FrozenContractModel):
    """Explicit unresolved target recorded rather than inventing graph nodes."""

    id: EntityId
    snapshot_id: EntityId
    evidence_file_id: EntityId
    evidence_line: LineNumber
    target_name: str = Field(min_length=1, max_length=512)
    kind: EdgeKind
    reason: str = Field(min_length=1, max_length=512)


class GraphResult(FrozenContractModel):
    """Complete or filtered graph view for a snapshot."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    unresolved: list[UnresolvedReference] = Field(default_factory=list)


class Chunk(FrozenContractModel):
    """Indexed source text chunk preserving 1-based inclusive line bounds."""

    id: EntityId
    snapshot_id: EntityId
    file_id: EntityId
    path: RelativePosixPath
    start_line: LineNumber
    end_line: LineNumber
    text: str = Field(min_length=1)
    symbol_id: EntityId | None = None
    content_hash: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _validate_span(self) -> Chunk:
        if self.end_line < self.start_line:
            raise ValueError("Chunk end_line must be >= start_line.")
        return self


class SearchFilters(FrozenContractModel):
    """Optional retrieval filters scoped within a single snapshot."""

    language: str | None = Field(default=None, max_length=64)
    path_prefix: str | None = Field(default=None, max_length=512)
    symbol_kind: SymbolKind | None = None


class SearchHit(FrozenContractModel):
    """Ranked chunk search result."""

    chunk: Chunk
    score: float
    retrieval_method: RetrievalMethod


class Citation(FrozenContractModel):
    """Verified evidence span referencing a snapshot file and chunk."""

    file_id: EntityId
    path: RelativePosixPath
    start_line: LineNumber
    end_line: LineNumber
    chunk_id: EntityId

    @model_validator(mode="after")
    def _validate_span(self) -> Citation:
        if self.end_line < self.start_line:
            raise ValueError("Citation end_line must be >= start_line.")
        return self


class Answer(FrozenContractModel):
    """Grounded Q&A response with verified citations or explicit abstention."""

    text: str
    citations: list[Citation] = Field(default_factory=list)
    insufficient_evidence: bool = False
    warnings: list[str] = Field(default_factory=list)


class SummaryEvidence(FrozenContractModel):
    """Source span supporting a generated summary."""

    file_id: EntityId
    path: RelativePosixPath
    start_line: LineNumber
    end_line: LineNumber

    @model_validator(mode="after")
    def _validate_span(self) -> SummaryEvidence:
        if self.end_line < self.start_line:
            raise ValueError("SummaryEvidence end_line must be >= start_line.")
        return self


class SummaryRecord(FrozenContractModel):
    """Persisted hierarchical summary for a file, module, or repository."""

    id: EntityId
    snapshot_id: EntityId
    scope_kind: SummaryScopeKind
    scope_id: str = Field(min_length=1, max_length=512)
    markdown: str = Field(min_length=1)
    evidence: list[SummaryEvidence] = Field(default_factory=list)
    model: str = Field(min_length=1, max_length=255)
    created_at: UtcDatetime


class Report(FrozenContractModel):
    """Exportable Markdown architecture/intelligence report for a snapshot."""

    id: EntityId
    snapshot_id: EntityId
    status: ReportStatus
    markdown: str | None = None
    model: str | None = Field(default=None, max_length=255)
    created_at: UtcDatetime


class LLMToolCall(FrozenContractModel):
    """Typed tool invocation emitted by an LLM provider."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    extra_content: dict[str, Any] | None = None


class LLMMessage(FrozenContractModel):
    """Normalized chat message passed to/from an LLM provider."""

    role: LLMMessageRole
    content: str
    tool_call_id: str | None = None
    tool_calls: list[LLMToolCall] = Field(default_factory=list)


class LLMTokenUsage(FrozenContractModel):
    """Provider token accounting for budget enforcement."""

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class LLMResult(FrozenContractModel):
    """Normalized response from an LLMProvider."""

    text: str
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    usage: LLMTokenUsage = Field(default_factory=LLMTokenUsage)
    finish_reason: LLMFinishReason = LLMFinishReason.STOP


class ToolDefinition(FrozenContractModel):
    """Allowlisted read-only tool schema exposed to the orchestrator."""

    name: AllowedToolName
    description: str = Field(min_length=1)
    parameters_schema: dict[str, Any]
