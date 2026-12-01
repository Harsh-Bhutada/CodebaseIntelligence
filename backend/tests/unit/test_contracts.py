"""
Purpose:
    Verify Phase 00 frozen domain contracts, Pydantic validation rules, positive
    1-based inclusive spans, UUID validation, path safety, OpenAPI DTO serialization,
    and protocol conformance via in-memory fakes.

Coverage:
    - Importability of all frozen models, protocols, and API DTOs.
    - Serialization round-trips for domain models and HTTP snake_case schemas.
    - Boundary/invalid cases: naive datetime rejection, invalid UUID rejection,
      end_line < start_line rejection, start_line < 1 rejection, path traversal and
      absolute/Windows path rejection, non-GitHub or credentialed URL rejection.
    - Runtime protocol conformance for pipeline and storage repository protocols.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with Phase 00 dev dependencies.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_contracts.py -v

Expected Results:
    All tests pass with exit code 0.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.schemas import (
    ChatRequest,
    ChatResponse,
    CreateRepositoryRequest,
    JobStatusResponse,
    PaginatedResponse,
    RepositoryJobAcceptedResponse,
    RepositorySummaryResponse,
    SearchRequest,
)
from app.contracts import (
    AnalysisService,
    Chunk,
    Chunker,
    ChunkStore,
    Citation,
    EdgeKind,
    Embedder,
    EmbeddingConfigMetadata,
    EntityId,
    FileCandidate,
    FileStore,
    GraphBuilder,
    GraphQuery,
    GraphResult,
    GraphStore,
    ImportRef,
    Job,
    JobKind,
    JobStage,
    JobStatus,
    JobStore,
    KeywordIndex,
    LLMMessage,
    LLMProvider,
    LLMResult,
    Orchestrator,
    Parser,
    ParseResult,
    RepoInput,
    Report,
    ReportStore,
    Repository,
    RepositoryReader,
    RepositoryStore,
    RepoSourceKind,
    Retriever,
    SearchFilters,
    SearchHit,
    Snapshot,
    SnapshotStatus,
    SnapshotStore,
    SourceFile,
    SummaryService,
    SummaryStore,
    Symbol,
    SymbolKind,
    SymbolStore,
    ToolDefinition,
    VectorIndex,
    new_entity_id,
)
from tests.fixtures.contracts_fixtures import (
    FILE_ID,
    REPO_ID,
    SNAPSHOT_ID,
    build_sample_answer,
    build_sample_chunk,
    build_sample_embedding_config,
    build_sample_file_candidate,
    build_sample_graph_result,
    build_sample_job,
    build_sample_parse_result,
    build_sample_report,
    build_sample_repository,
    build_sample_search_hit,
    build_sample_snapshot,
    build_sample_source_file,
    build_sample_summary,
)


def test_new_entity_id_and_domain_round_trip() -> None:
    generated = new_entity_id()
    assert len(generated) == 36
    models = [
        build_sample_repository(),
        build_sample_snapshot(),
        build_sample_job(),
        build_sample_source_file(),
        build_sample_parse_result(),
        build_sample_graph_result(),
        build_sample_chunk(),
        build_sample_search_hit(),
        build_sample_answer(),
        build_sample_summary(),
        build_sample_report(),
        build_sample_embedding_config(),
    ]
    for model in models:
        dumped = model.model_dump(mode="json")
        reloaded = type(model).model_validate(dumped)
        assert reloaded == model


def test_rejects_invalid_uuid_and_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        Repository(
            id="not-a-uuid",
            name="bad",
            source_kind=RepoSourceKind.LOCAL,
            source_location="repo",
            created_at=datetime.fromisoformat("2026-11-30T10:00:00+00:00"),
        )

    with pytest.raises(ValidationError):
        Repository(
            id=REPO_ID,
            name="bad",
            source_kind=RepoSourceKind.LOCAL,
            source_location="repo",
            created_at=datetime(2026, 11, 30, 10, 0, 0),  # naive datetime
        )


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "/abs/unix.py",
        "C:\\abs\\win.py",
        "C:/abs/win.py",
        "pkg/../escape.py",
        "pkg\\sub\\file.py",
        "./relative.py",
    ],
)
def test_rejects_non_relative_or_traversal_paths(bad_path: str) -> None:
    with pytest.raises(ValidationError):
        FileCandidate(
            path=bad_path,
            content="pass\n",
            content_hash="sha256:000",
            language="python",
            line_count=1,
        )


def test_rejects_invalid_line_spans() -> None:
    with pytest.raises(ValidationError):
        Symbol(
            id=new_entity_id(),
            file_id=FILE_ID,
            qualified_name="pkg.fn",
            kind=SymbolKind.FUNCTION,
            start_line=0,
            end_line=1,
        )

    with pytest.raises(ValidationError):
        Citation(
            file_id=FILE_ID,
            path="pkg/mod.py",
            start_line=10,
            end_line=5,
            chunk_id=new_entity_id(),
        )


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://github.com/org/repo",
        "https://gitlab.com/org/repo",
        "https://user:pass@github.com/org/repo",
        "https://github.com/onlyowner",
        "https://github.com/org/repo?token=abc",
    ],
)
def test_repo_input_rejects_unsafe_github_urls(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        RepoInput(kind=RepoSourceKind.GITHUB, location=bad_url)


def test_repo_input_accepts_public_https_github_url() -> None:
    item = RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/fastapi/fastapi")
    assert item.kind == RepoSourceKind.GITHUB


def test_api_dto_bounds_and_serialization() -> None:
    req = CreateRepositoryRequest(
        source=RepoInput(kind=RepoSourceKind.LOCAL, location="sample"),
        allow_external_llm=False,
    )
    assert req.allow_external_llm is False

    with pytest.raises(ValidationError):
        SearchRequest(query="auth", limit=21)

    with pytest.raises(ValidationError):
        ChatRequest(
            question="Where is auth?",
            history=[{"role": "user", "content": "hi"}] * 21,
        )

    repo = build_sample_repository()
    page = PaginatedResponse[RepositorySummaryResponse](
        items=[RepositorySummaryResponse.model_validate(repo.model_dump())],
        total=1,
        limit=50,
        offset=0,
    )
    assert page.model_dump(mode="json")["total"] == 1

    answer = build_sample_answer()
    chat_resp = ChatResponse.model_validate(answer.model_dump())
    assert len(chat_resp.citations) == 1


class _FakeImplementation:
    """Minimal fake implementing protocol shapes to verify structural typing."""

    @property
    def model_name(self) -> str:
        return "BAAI/bge-small-en-v1.5"

    @property
    def model_revision(self) -> str:
        return ""

    @property
    def dimension(self) -> int:
        return 384

    def read(self, source: RepoInput) -> Iterable[FileCandidate]:
        return [build_sample_file_candidate()]

    def parse(self, file: SourceFile) -> ParseResult:
        return build_sample_parse_result()

    def chunk(self, file: SourceFile, parse_result: ParseResult | None = None) -> list[Chunk]:
        return [build_sample_chunk()]

    def build(
        self,
        snapshot_id: EntityId,
        files: Sequence[SourceFile],
        parse_results: Sequence[ParseResult],
    ) -> GraphResult:
        return build_sample_graph_result()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 384 for _ in texts]

    def upsert(
        self,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        embedding_config: EmbeddingConfigMetadata,
    ) -> None:
        return None

    def index_chunks(self, snapshot_id: EntityId, chunks: Sequence[Chunk]) -> None:
        return None

    def delete_snapshot(self, snapshot_id: EntityId) -> None:
        return None

    def search(
        self,
        snapshot_id: EntityId,
        query_or_vector: Any,
        limit: int,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        return [build_sample_search_hit()]

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        return build_sample_graph_result()

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        return build_sample_graph_result()

    def generate(
        self,
        messages_or_snapshot: Any,
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> Any:
        if isinstance(messages_or_snapshot, str):
            return build_sample_report()
        return LLMResult(text="ok")

    def answer(
        self,
        snapshot_id: EntityId,
        question: str,
        history: Sequence[LLMMessage] | None = None,
    ) -> Any:
        return build_sample_answer()

    def submit(self, source: RepoInput, allow_external_llm: bool = False) -> Job:
        return build_sample_job()

    def reindex(self, repo_id: EntityId) -> Job:
        return build_sample_job()

    def delete_repository(self, repo_id: EntityId) -> Job:
        return build_sample_job()

    def create(self, item: Any) -> Any:
        return item

    def get(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def list_paginated(self, limit: int, offset: int) -> tuple[list[Repository], int]:
        return ([], 0)

    def set_active_snapshot(
        self, repo_id: EntityId, snapshot_id: EntityId | None
    ) -> Repository:
        return build_sample_repository()

    def delete(self, entity_id: EntityId) -> None:
        return None

    def list_by_repo(self, repo_id: EntityId) -> list[Snapshot]:
        return []

    def update_status(self, snapshot_id: EntityId, status: SnapshotStatus) -> Snapshot:
        return build_sample_snapshot()

    def update_progress(
        self,
        job_id: EntityId,
        status: JobStatus,
        stage: JobStage,
        progress: float | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> Job:
        return build_sample_job()

    def mark_interrupted_failed(self) -> int:
        return 0

    def save_many(self, *args: Any, **kwargs: Any) -> None:
        return None

    def get_by_path(self, snapshot_id: EntityId, path: str) -> SourceFile | None:
        return None

    def list_by_snapshot(self, *args: Any, **kwargs: Any) -> Any:
        return []

    def list_imports_by_file(self, file_id: EntityId) -> list[ImportRef]:
        return []

    def save_graph(self, snapshot_id: EntityId, graph: GraphResult) -> None:
        return None

    def load_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        return build_sample_graph_result()

    def get_many(self, snapshot_id: EntityId, chunk_ids: Sequence[EntityId]) -> list[Chunk]:
        return []

    def save(self, item: Any) -> Any:
        return item

    def get_latest(self, snapshot_id: EntityId) -> Report | None:
        return None


def test_all_frozen_protocols_are_runtime_checkable() -> None:
    fake = _FakeImplementation()
    protocols = (
        RepositoryReader,
        Parser,
        Chunker,
        GraphBuilder,
        Embedder,
        VectorIndex,
        KeywordIndex,
        Retriever,
        GraphQuery,
        LLMProvider,
        Orchestrator,
        SummaryService,
        AnalysisService,
        RepositoryStore,
        SnapshotStore,
        JobStore,
        FileStore,
        SymbolStore,
        GraphStore,
        ChunkStore,
        SummaryStore,
        ReportStore,
    )
    for proto in protocols:
        assert isinstance(fake, proto), f"Fake failed protocol check for {proto.__name__}"
    assert SNAPSHOT_ID == build_sample_snapshot().id


def test_detached_deletion_job_contract_allows_nullable_repo_id() -> None:
    sample = build_sample_job()
    detached = Job(
        id=sample.id,
        repo_id=None,
        snapshot_id=None,
        kind=JobKind.DELETE,
        status=JobStatus.SUCCEEDED,
        stage=JobStage.DELETING,
        progress=1.0,
        created_at=sample.created_at,
        updated_at=sample.updated_at,
    )
    dto = JobStatusResponse.model_validate(detached.model_dump(mode="json"))
    assert dto.repo_id is None
    assert dto.snapshot_id is None
    assert dto.kind == JobKind.DELETE
    assert dto.status == JobStatus.SUCCEEDED

    with pytest.raises(ValidationError):
        RepositoryJobAcceptedResponse(
            repo_id=None,  # type: ignore[arg-type]
            snapshot_id=None,
            job_id=sample.id,
        )
