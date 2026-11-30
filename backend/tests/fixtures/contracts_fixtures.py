"""Synthetic Phase 00 fixtures for frozen contracts and API DTOs (no real secrets)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.contracts.models import (
    Answer,
    Chunk,
    Citation,
    Edge,
    EdgeKind,
    EmbeddingConfigMetadata,
    FileCandidate,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    ImportRef,
    Job,
    JobKind,
    JobStage,
    JobStatus,
    ParseResult,
    RepoInput,
    Report,
    ReportStatus,
    Repository,
    RepoSourceKind,
    RetrievalMethod,
    SearchHit,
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

FIXTURE_NOW = datetime(2026, 11, 30, 10, 0, 0, tzinfo=UTC)
REPO_ID = "11111111-1111-4111-8111-111111111111"
SNAPSHOT_ID = "22222222-2222-4222-8222-222222222222"
JOB_ID = "33333333-3333-4333-8333-333333333333"
FILE_ID = "44444444-4444-4444-8444-444444444444"
SYMBOL_ID = "55555555-5555-4555-8555-555555555555"
NODE_FILE_ID = "66666666-6666-4666-8666-666666666666"
NODE_SYMBOL_ID = "77777777-7777-4777-8777-777777777777"
EDGE_ID = "88888888-8888-4888-8888-888888888888"
UNRESOLVED_ID = "99999999-9999-4999-8999-999999999999"
CHUNK_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SUMMARY_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
REPORT_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def build_sample_repo_input() -> RepoInput:
    return RepoInput(kind=RepoSourceKind.LOCAL, location="fixtures/sample_repo")


def build_sample_repository() -> Repository:
    return Repository(
        id=REPO_ID,
        name="sample_repo",
        source_kind=RepoSourceKind.LOCAL,
        source_location="fixtures/sample_repo",
        allow_external_llm=False,
        active_snapshot_id=SNAPSHOT_ID,
        created_at=FIXTURE_NOW,
    )


def build_sample_snapshot() -> Snapshot:
    return Snapshot(
        id=SNAPSHOT_ID,
        repo_id=REPO_ID,
        revision="local-sha256-abc123",
        status=SnapshotStatus.READY,
        parser_version="0.1.0",
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_model_revision="",
        embedding_dimension=384,
        embedding_normalize=True,
        created_at=FIXTURE_NOW,
    )


def build_sample_job() -> Job:
    return Job(
        id=JOB_ID,
        repo_id=REPO_ID,
        snapshot_id=SNAPSHOT_ID,
        kind=JobKind.INGEST,
        status=JobStatus.SUCCEEDED,
        stage=JobStage.FINALIZING,
        progress=1.0,
        created_at=FIXTURE_NOW,
        updated_at=FIXTURE_NOW,
    )


def build_sample_file_candidate() -> FileCandidate:
    return FileCandidate(
        path="app/auth/tokens.py",
        content="def verify_token(token: str) -> bool:\n    return bool(token)\n",
        content_hash="sha256:deadbeef",
        language="python",
        line_count=2,
    )


def build_sample_source_file() -> SourceFile:
    candidate = build_sample_file_candidate()
    return SourceFile(
        id=FILE_ID,
        snapshot_id=SNAPSHOT_ID,
        path=candidate.path,
        content=candidate.content,
        content_hash=candidate.content_hash,
        language=candidate.language,
        line_count=candidate.line_count,
    )


def build_sample_parse_result() -> ParseResult:
    symbol = Symbol(
        id=SYMBOL_ID,
        file_id=FILE_ID,
        qualified_name="app.auth.tokens.verify_token",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=2,
        parent_id=None,
    )
    imp = ImportRef(
        file_id=FILE_ID,
        module="typing",
        imported_name="Annotated",
        alias=None,
        line=1,
    )
    return ParseResult(symbols=[symbol], imports=[imp], diagnostics=[])


def build_sample_graph_result() -> GraphResult:
    file_node = GraphNode(
        id=NODE_FILE_ID,
        snapshot_id=SNAPSHOT_ID,
        file_id=FILE_ID,
        symbol_id=None,
        kind=GraphNodeKind.FILE,
        label="app/auth/tokens.py",
    )
    sym_node = GraphNode(
        id=NODE_SYMBOL_ID,
        snapshot_id=SNAPSHOT_ID,
        file_id=FILE_ID,
        symbol_id=SYMBOL_ID,
        kind=GraphNodeKind.SYMBOL,
        label="app.auth.tokens.verify_token",
    )
    edge = Edge(
        id=EDGE_ID,
        snapshot_id=SNAPSHOT_ID,
        source_id=NODE_FILE_ID,
        target_id=NODE_SYMBOL_ID,
        kind=EdgeKind.DEFINES,
        confidence=1.0,
        evidence_file_id=FILE_ID,
        evidence_line=1,
    )
    unresolved = UnresolvedReference(
        id=UNRESOLVED_ID,
        snapshot_id=SNAPSHOT_ID,
        evidence_file_id=FILE_ID,
        evidence_line=2,
        target_name="external_auth.check",
        kind=EdgeKind.CALLS,
        reason="external_module_not_in_snapshot",
    )
    return GraphResult(nodes=[file_node, sym_node], edges=[edge], unresolved=[unresolved])


def build_sample_chunk() -> Chunk:
    return Chunk(
        id=CHUNK_ID,
        snapshot_id=SNAPSHOT_ID,
        file_id=FILE_ID,
        path="app/auth/tokens.py",
        start_line=1,
        end_line=2,
        text="def verify_token(token: str) -> bool:\n    return bool(token)",
        symbol_id=SYMBOL_ID,
        content_hash="sha256:chunk001",
    )


def build_sample_answer() -> Answer:
    citation = Citation(
        file_id=FILE_ID,
        path="app/auth/tokens.py",
        start_line=1,
        end_line=2,
        chunk_id=CHUNK_ID,
    )
    return Answer(
        text="Token verification is implemented in `verify_token`.",
        citations=[citation],
        insufficient_evidence=False,
        warnings=[],
    )


def build_sample_search_hit() -> SearchHit:
    return SearchHit(
        chunk=build_sample_chunk(),
        score=0.92,
        retrieval_method=RetrievalMethod.VECTOR,
    )


def build_sample_summary() -> SummaryRecord:
    return SummaryRecord(
        id=SUMMARY_ID,
        snapshot_id=SNAPSHOT_ID,
        scope_kind=SummaryScopeKind.FILE,
        scope_id=FILE_ID,
        markdown="Defines token verification helper.",
        evidence=[
            SummaryEvidence(
                file_id=FILE_ID,
                path="app/auth/tokens.py",
                start_line=1,
                end_line=2,
            )
        ],
        model="openai/gpt-oss-120b",
        created_at=FIXTURE_NOW,
    )


def build_sample_report() -> Report:
    return Report(
        id=REPORT_ID,
        snapshot_id=SNAPSHOT_ID,
        status=ReportStatus.READY,
        markdown="# Architecture Report\n\n- Token verification in `app/auth/tokens.py`.\n",
        model="openai/gpt-oss-120b",
        created_at=FIXTURE_NOW,
    )


def build_sample_embedding_config() -> EmbeddingConfigMetadata:
    return EmbeddingConfigMetadata(
        model="BAAI/bge-small-en-v1.5",
        revision="",
        dimension=384,
        normalize=True,
    )
