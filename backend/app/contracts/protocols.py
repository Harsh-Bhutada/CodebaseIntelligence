"""Frozen synchronous service, adapter, and storage repository protocols for Phase 00."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Protocol, runtime_checkable

from app.contracts.models import (
    Answer,
    Chunk,
    EdgeKind,
    EmbeddingConfigMetadata,
    EntityId,
    FileCandidate,
    GraphResult,
    ImportRef,
    Job,
    JobStage,
    JobStatus,
    LLMMessage,
    LLMResult,
    ParseResult,
    RepoInput,
    Report,
    Repository,
    SearchFilters,
    SearchHit,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    SummaryRecord,
    SummaryScopeKind,
    Symbol,
    ToolDefinition,
)


@runtime_checkable
class RepositoryReader(Protocol):
    """Enumerates and normalizes bounded text files from an approved source."""

    def read(self, source: RepoInput) -> Iterable[FileCandidate]: ...


@runtime_checkable
class Parser(Protocol):
    """Extracts symbols, imports, and diagnostics deterministically from a SourceFile."""

    def parse(self, file: SourceFile) -> ParseResult: ...


@runtime_checkable
class Chunker(Protocol):
    """Splits a SourceFile into bounded Chunks preserving 1-based line spans."""

    def chunk(self, file: SourceFile, parse_result: ParseResult | None = None) -> list[Chunk]: ...


@runtime_checkable
class GraphBuilder(Protocol):
    """Builds a snapshot-scoped dependency and conservative call graph."""

    def build(
        self,
        snapshot_id: EntityId,
        files: Sequence[SourceFile],
        parse_results: Sequence[ParseResult],
    ) -> GraphResult: ...


@runtime_checkable
class Embedder(Protocol):
    """Generates normalized embeddings locally and exposes model metadata for validation."""

    @property
    def model_name(self) -> str: ...

    @property
    def model_revision(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class VectorIndex(Protocol):
    """Derived vector index keyed by chunk ID with snapshot isolation."""

    def upsert(
        self,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        embedding_config: EmbeddingConfigMetadata,
    ) -> None: ...

    def search(
        self, snapshot_id: EntityId, vector: Sequence[float], limit: int
    ) -> list[SearchHit]: ...

    def delete_snapshot(self, snapshot_id: EntityId) -> None: ...


@runtime_checkable
class KeywordIndex(Protocol):
    """Snapshot-scoped lexical/BM25 keyword index."""

    def index_chunks(self, snapshot_id: EntityId, chunks: Sequence[Chunk]) -> None: ...

    def search(self, snapshot_id: EntityId, query: str, limit: int) -> list[SearchHit]: ...

    def delete_snapshot(self, snapshot_id: EntityId) -> None: ...


@runtime_checkable
class Retriever(Protocol):
    """Hybrid search facade combining vector, keyword, reranking, and graph expansion."""

    def search(
        self,
        snapshot_id: EntityId,
        query: str,
        limit: int,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]: ...


@runtime_checkable
class GraphQuery(Protocol):
    """Read-only graph query service used by retrieval expansion and API handlers."""

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult: ...

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult: ...


@runtime_checkable
class LLMProvider(Protocol):
    """Normalized provider interface with sequential, app-controlled tool calling."""

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult: ...


@runtime_checkable
class Orchestrator(Protocol):
    """Grounded Q&A orchestrator with server-side snapshot scope and citation validation."""

    def answer(
        self,
        snapshot_id: EntityId,
        question: str,
        history: Sequence[LLMMessage] | None = None,
    ) -> Answer: ...


@runtime_checkable
class SummaryService(Protocol):
    """Generates hierarchical summaries and exportable Markdown reports."""

    def generate(self, snapshot_id: EntityId) -> Report: ...


@runtime_checkable
class AnalysisService(Protocol):
    """Application service managing repository ingestion, reindex, and deletion jobs."""

    def submit(self, source: RepoInput, allow_external_llm: bool = False) -> Job: ...

    def reindex(self, repo_id: EntityId) -> Job: ...

    def delete_repository(self, repo_id: EntityId) -> Job: ...


# ---------------------------------------------------------------------------
# Frozen Storage Repository Protocols (PostgreSQL authoritative metadata)
# ---------------------------------------------------------------------------


@runtime_checkable
class RepositoryStore(Protocol):
    """Persistence contract for Repository records."""

    def create(self, repo: Repository) -> Repository: ...

    def get(self, repo_id: EntityId) -> Repository | None: ...

    def list_paginated(self, limit: int, offset: int) -> tuple[list[Repository], int]: ...

    def set_active_snapshot(
        self, repo_id: EntityId, snapshot_id: EntityId | None
    ) -> Repository: ...

    def delete(self, repo_id: EntityId) -> None: ...


@runtime_checkable
class SnapshotStore(Protocol):
    """Persistence contract for Snapshot records."""

    def create(self, snapshot: Snapshot) -> Snapshot: ...

    def get(self, snapshot_id: EntityId) -> Snapshot | None: ...

    def list_by_repo(self, repo_id: EntityId) -> list[Snapshot]: ...

    def update_status(self, snapshot_id: EntityId, status: SnapshotStatus) -> Snapshot: ...

    def delete(self, snapshot_id: EntityId) -> None: ...


@runtime_checkable
class JobStore(Protocol):
    """Persistence contract for Job lifecycle records.

    Detached historical jobs (such as completed repository deletion jobs) remain
    queryable by ``job_id`` with ``repo_id=None`` and ``snapshot_id=None`` via
    ``ON DELETE SET NULL`` once their parent repository has been deleted.
    """

    def create(self, job: Job) -> Job: ...

    def get(self, job_id: EntityId) -> Job | None: ...

    def update_progress(
        self,
        job_id: EntityId,
        status: JobStatus,
        stage: JobStage,
        progress: float | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> Job: ...

    def mark_interrupted_failed(self) -> int: ...


@runtime_checkable
class FileStore(Protocol):
    """Persistence contract for snapshot-scoped SourceFile records."""

    def save_many(self, files: Sequence[SourceFile]) -> None: ...

    def get(self, snapshot_id: EntityId, file_id: EntityId) -> SourceFile | None: ...

    def get_by_path(self, snapshot_id: EntityId, path: str) -> SourceFile | None: ...

    def list_by_snapshot(
        self, snapshot_id: EntityId, limit: int, offset: int
    ) -> tuple[list[SourceFile], int]: ...


@runtime_checkable
class SymbolStore(Protocol):
    """Persistence contract for Symbol and ImportRef records."""

    def save_many(self, symbols: Sequence[Symbol], imports: Sequence[ImportRef]) -> None: ...

    def get(self, snapshot_id: EntityId, symbol_id: EntityId) -> Symbol | None: ...

    def list_by_snapshot(
        self,
        snapshot_id: EntityId,
        file_id: EntityId | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Symbol], int]: ...

    def list_imports_by_file(self, file_id: EntityId) -> list[ImportRef]: ...


@runtime_checkable
class GraphStore(Protocol):
    """Persistence contract for GraphNode, Edge, and UnresolvedReference records."""

    def save_graph(self, snapshot_id: EntityId, graph: GraphResult) -> None: ...

    def load_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult: ...


@runtime_checkable
class ChunkStore(Protocol):
    """Persistence contract for Chunk records."""

    def save_many(self, chunks: Sequence[Chunk]) -> None: ...

    def get_many(self, snapshot_id: EntityId, chunk_ids: Sequence[EntityId]) -> list[Chunk]: ...

    def list_by_snapshot(
        self, snapshot_id: EntityId, file_id: EntityId | None = None
    ) -> list[Chunk]: ...


@runtime_checkable
class SummaryStore(Protocol):
    """Persistence contract for SummaryRecord items."""

    def save(self, summary: SummaryRecord) -> SummaryRecord: ...

    def get(
        self, snapshot_id: EntityId, scope_kind: SummaryScopeKind, scope_id: str
    ) -> SummaryRecord | None: ...

    def list_by_snapshot(self, snapshot_id: EntityId) -> list[SummaryRecord]: ...


@runtime_checkable
class ReportStore(Protocol):
    """Persistence contract for generated Markdown Report records."""

    def save(self, report: Report) -> Report: ...

    def get_latest(self, snapshot_id: EntityId) -> Report | None: ...
