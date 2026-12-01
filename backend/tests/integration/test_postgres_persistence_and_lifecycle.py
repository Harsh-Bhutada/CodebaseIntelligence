"""
Purpose:
    Verify Phase 05 PostgreSQL persistence, Alembic migrations, storage protocol compliance,
    dev/test DB isolation guards, bounded background job execution, historical snapshot retention
    with lazy BM25 reconstruction, interrupted startup recovery, and atomic deletion retaining
    detached DELETE jobs against the real local PostgreSQL 16.16 `codeintel_test` database.

Coverage:
    - Alembic `upgrade head` -> `downgrade base` -> `upgrade head` on `codeintel_test` only.
    - Explicit isolation checks: never falls back from TEST_DATABASE_URL to DATABASE_URL, rejects
      dev DB names and `postgres`/`codeintel_app` users, and verifies `SELECT current_database(),
      current_user`.
    - All 9 PostgreSQL storage adapters, transaction rollback, and cross-snapshot isolation.
    - PostgresAnalysisService local + mocked GitHub ingestion, immutable commit SHA revision,
      bounded concurrency/queue capacity, concurrent repo job ConflictError, reindex retention,
      historical snapshot hybrid retrieval, failed reindex preservation, startup recovery, and
      atomic DELETE job SUCCEEDED + repository deletion (`ON DELETE SET NULL`).

Prerequisites:
    - Native Windows PostgreSQL 16.16 running with `codeintel_test_app` / `codeintel_test`.
    - `backend/.env` configured with distinct `DATABASE_URL` and `TEST_DATABASE_URL`.
    - Dependencies synced (`uv sync --extra dev` / `uv lock`).

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest
        tests/integration/test_postgres_persistence_and_lifecycle.py -v

Expected Results:
    All PostgreSQL integration tests pass with exit code 0 without touching `codeintel_dev`.
"""

from __future__ import annotations

import io
import os
import threading
import zipfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

from app.contracts.models import (
    Chunk,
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
    LLMMessage,
    LLMResult,
    RepoInput,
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
    new_entity_id,
)
from app.core.config import Settings
from app.core.errors import (
    BudgetExceededError,
    InvalidInputError,
    SnapshotNotReadyError,
)
from app.ingestion.github import GitHubRepositoryReader
from app.ingestion.local import LocalRepositoryReader
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.analysis_lifecycle import (
    ConflictError,
    PostgresAnalysisService,
    recover_on_startup,
)
from app.storage.database import create_db_engine, session_scope
from app.storage.postgres import PostgresStorageBundle

TEST_REPO_SHA = "1234567890abcdef1234567890abcdef12345678"


def _resolve_verified_test_db_url() -> str:
    """Load ONLY TEST_DATABASE_URL and enforce strict safeguards against targeting dev DBs."""
    settings = Settings()
    test_url = (
        os.environ.get("TEST_DATABASE_URL", "").strip()
        or settings.test_database_url.get_secret_value().strip()
    )
    if not test_url:
        raise RuntimeError(
            "TEST_DATABASE_URL must be configured for Phase 05 PostgreSQL integration tests."
        )

    dev_url = (
        os.environ.get("DATABASE_URL", "").strip()
        or settings.database_url.get_secret_value().strip()
    )
    if dev_url and test_url == dev_url:
        raise RuntimeError("TEST_DATABASE_URL must never equal DATABASE_URL.")

    parsed = urlparse(test_url)
    db_name = parsed.path.lstrip("/")
    username = parsed.username or ""

    if not db_name.endswith("_test"):
        raise RuntimeError(
            f"Refusing destructive integration tests on non-test database: {db_name!r}."
        )
    if username in {"postgres", "codeintel_app"}:
        raise RuntimeError(
            f"Refusing integration tests using non-test PostgreSQL role: {username!r}."
        )
    if dev_url:
        dev_db = urlparse(dev_url).path.lstrip("/")
        if dev_db and dev_db == db_name:
            raise RuntimeError(
                "TEST_DATABASE_URL points to the same database name as DATABASE_URL."
            )
    return test_url


def _alembic_config(test_url: str) -> Config:
    backend_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", test_url.replace("%", "%%"))
    return cfg


def _clean_all_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE repositories SET active_snapshot_id = NULL"))
        conn.execute(text("DELETE FROM jobs"))
        conn.execute(text("DELETE FROM repositories"))


@pytest.fixture(scope="module")
def migrated_test_engine() -> Iterator[Engine]:
    test_url = _resolve_verified_test_db_url()
    engine = create_db_engine(test_url, pool_size=4, max_overflow=2)

    with engine.connect() as conn:
        current_db, current_user = conn.execute(
            text("SELECT current_database(), current_user")
        ).one()
        assert str(current_db).endswith("_test")
        assert str(current_user) not in {"postgres", "codeintel_app"}

    # Validate empty-DB migration round-trip: downgrade -> upgrade head.
    cfg = _alembic_config(test_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    _clean_all_tables(engine)
    try:
        yield engine
    finally:
        _clean_all_tables(engine)
        engine.dispose()


@pytest.fixture
def storage(migrated_test_engine: Engine) -> PostgresStorageBundle:
    _clean_all_tables(migrated_test_engine)
    return PostgresStorageBundle(engine=migrated_test_engine)


class _FakeEmbedder:
    model_name = "fake-phase05-embedder"
    model_revision = "rev-05"
    dimension = 4

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for raw_text in texts:
            lower = raw_text.lower()
            vectors.append(
                [
                    1.0 if "verify_token" in lower else 0.1,
                    1.0 if "render_invoice" in lower else 0.1,
                    0.5 if "v2" in lower else 0.2,
                    0.3,
                ]
            )
        return vectors


class _FakeLLMProvider:
    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: object = None,
        response_schema: object = None,
    ) -> LLMResult:
        return LLMResult(text="Grounded fake answer.")


def _mock_github_archive_transport(
    files: dict[str, str], sha: str = TEST_REPO_SHA
) -> httpx.MockTransport:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w") as zf:
        for rel_path, content in files.items():
            zf.writestr(f"octo-sample-{sha}/{rel_path}", content)
    zip_bytes = buf.getvalue()

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/repos/octo/sample":
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        if url == "https://api.github.com/repos/octo/sample/commits/main":
            return httpx.Response(200, json={"sha": sha})
        if url == f"https://api.github.com/repos/octo/sample/zipball/{sha}":
            return httpx.Response(
                302, headers={"Location": f"https://codeload.github.com/octo/sample/zip/{sha}"}
            )
        if url == f"https://codeload.github.com/octo/sample/zip/{sha}":
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    return httpx.MockTransport(_handler)


def test_alembic_schema_and_dev_isolation_verified(migrated_test_engine: Engine) -> None:
    inspector = inspect(migrated_test_engine)
    tables = set(inspector.get_table_names())
    assert {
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
        "alembic_version",
    }.issubset(tables)

    job_cols = {col["name"]: col for col in inspector.get_columns("jobs")}
    assert job_cols["repo_id"]["nullable"] is True
    job_fks = inspector.get_foreign_keys("jobs")
    repo_fk = next(fk for fk in job_fks if fk["referred_table"] == "repositories")
    assert repo_fk["options"].get("ondelete") == "SET NULL"


def test_postgres_stores_roundtrip_rollback_and_snapshot_isolation(
    storage: PostgresStorageBundle,
) -> None:
    now = datetime.now(UTC)
    repo = storage.repositories.create(
        Repository(
            id=new_entity_id(),
            name="store-test",
            source_kind=RepoSourceKind.LOCAL,
            source_location="store-test",
            allow_external_llm=False,
            created_at=now,
        )
    )
    snap_a = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="rev-a",
            status=SnapshotStatus.STAGING,
            parser_version="p05",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )
    snap_b = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="rev-b",
            status=SnapshotStatus.READY,
            parser_version="p05",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )

    with pytest.raises(SnapshotNotReadyError):
        storage.repositories.set_active_snapshot(repo.id, snap_a.id)

    # JobStore requires valid repo_id on create
    with pytest.raises(InvalidInputError):
        storage.jobs.create(
            Job(
                id=new_entity_id(),
                repo_id=None,
                kind=JobKind.INGEST,
                status=JobStatus.QUEUED,
                stage=JobStage.QUEUED,
                created_at=now,
                updated_at=now,
            )
        )

    file_a = SourceFile(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        path="pkg/a.py",
        content="def alpha():\n    return 1\n",
        content_hash="sha256:a",
        language="python",
        line_count=2,
    )
    file_b = SourceFile(
        id=new_entity_id(),
        snapshot_id=snap_b.id,
        path="pkg/b.py",
        content="def beta():\n    return 2\n",
        content_hash="sha256:b",
        language="python",
        line_count=2,
    )
    storage.files.save_many([file_a, file_b])
    assert storage.files.get(snap_a.id, file_b.id) is None
    assert storage.files.get_by_path(snap_b.id, "pkg/b.py") == file_b

    sym_a = Symbol(
        id=new_entity_id(),
        file_id=file_a.id,
        qualified_name="pkg.a.alpha",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=2,
    )
    imp_a = ImportRef(file_id=file_a.id, module="os", line=1)
    storage.symbols.save_many([sym_a], [imp_a])
    assert storage.symbols.get(snap_b.id, sym_a.id) is None
    assert storage.symbols.get(snap_a.id, sym_a.id) == sym_a
    assert len(storage.symbols.list_imports_by_file(file_a.id)) == 1

    node_file = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        file_id=file_a.id,
        kind=GraphNodeKind.FILE,
        label="pkg/a.py",
    )
    node_sym = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        file_id=file_a.id,
        symbol_id=sym_a.id,
        kind=GraphNodeKind.SYMBOL,
        label="pkg.a.alpha",
    )
    edge = Edge(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        source_id=node_file.id,
        target_id=node_sym.id,
        kind=EdgeKind.DEFINES,
        confidence=1.0,
        evidence_file_id=file_a.id,
        evidence_line=1,
    )
    unres = UnresolvedReference(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        evidence_file_id=file_a.id,
        evidence_line=1,
        target_name="missing_mod",
        kind=EdgeKind.IMPORTS,
        reason="not found",
    )
    storage.graphs.save_graph(
        snap_a.id, GraphResult(nodes=[node_file, node_sym], edges=[edge], unresolved=[unres])
    )
    loaded = storage.graphs.load_graph(snap_a.id, node_id=node_file.id, depth=1)
    assert len(loaded.nodes) == 2
    assert len(loaded.edges) == 1
    assert len(storage.graphs.load_graph(snap_b.id).nodes) == 0

    chunk_a = Chunk(
        id=new_entity_id(),
        snapshot_id=snap_a.id,
        file_id=file_a.id,
        path=file_a.path,
        symbol_id=sym_a.id,
        start_line=1,
        end_line=2,
        text=file_a.content,
        content_hash="sha256:ca",
    )
    storage.chunks.save_many([chunk_a])
    assert storage.chunks.get_many(snap_b.id, [chunk_a.id]) == []
    assert storage.chunks.get_many(snap_a.id, [chunk_a.id]) == [chunk_a]

    summary = SummaryRecord(
        id=new_entity_id(),
        snapshot_id=snap_b.id,
        scope_kind=SummaryScopeKind.FILE,
        scope_id=file_b.id,
        markdown="Beta summary",
        evidence=[SummaryEvidence(file_id=file_b.id, path="pkg/b.py", start_line=1, end_line=2)],
        model="fake",
        created_at=now,
    )
    storage.summaries.save(summary)
    assert storage.summaries.get(snap_b.id, SummaryScopeKind.FILE, file_b.id) == summary

    report = Report(
        id=new_entity_id(),
        snapshot_id=snap_b.id,
        status=ReportStatus.READY,
        markdown="# Report",
        model="fake",
        created_at=now,
    )
    storage.reports.save(report)
    assert storage.reports.get_latest(snap_b.id) == report

    # Verify rollback safety leaves no phantom rows.
    phantom_id = new_entity_id()
    with pytest.raises(RuntimeError, match="forced"):
        with session_scope(storage.session_factory) as session:
            from app.storage.schema import RepositoryRow

            session.add(
                RepositoryRow(
                    id=phantom_id,
                    name="phantom",
                    source_kind="local",
                    source_location="phantom",
                    allow_external_llm=False,
                    created_at=now,
                )
            )
            raise RuntimeError("forced")
    assert storage.repositories.get(phantom_id) is None


def test_full_lifecycle_reindex_historical_query_github_and_atomic_delete(
    storage: PostgresStorageBundle,
    tmp_path: Path,
) -> None:
    roots = tmp_path / "roots"
    repo_dir = roots / "app_repo"
    (repo_dir / "pkg").mkdir(parents=True)
    (repo_dir / "pkg" / "auth.py").write_text(
        "def verify_token(token: str) -> bool:\n    return bool(token)\n",
        encoding="utf-8",
    )

    chroma_dir = tmp_path / "chroma"
    vector_index = ChromaVectorIndex(
        persist_dir=chroma_dir,
        collection_name=f"col_{new_entity_id()[:8]}",
    )
    local_reader = LocalRepositoryReader(allowed_roots=[roots])
    github_reader = GitHubRepositoryReader(
        transport=_mock_github_archive_transport(
            {"pkg/billing.py": "def render_invoice(total: int) -> int:\n    return total\n"}
        )
    )

    service = PostgresAnalysisService(
        storage=storage,
        local_reader=local_reader,
        github_reader=github_reader,
        embedder=_FakeEmbedder(),
        vector_index=vector_index,
        llm_provider=_FakeLLMProvider(),
        max_concurrent_jobs=1,
        max_queued_jobs=10,
        evict_superseded_bm25=True,
    )
    try:
        # 1. Local ingest -> SUCCEEDED + READY active snapshot
        ingest_job = service.submit(
            RepoInput(kind=RepoSourceKind.LOCAL, location="app_repo"), allow_external_llm=False
        )
        done_ingest = service.wait_for_job(ingest_job.id)
        assert done_ingest.status == JobStatus.SUCCEEDED
        assert done_ingest.stage == JobStage.FINALIZING
        assert done_ingest.progress == 1.0
        assert done_ingest.snapshot_id is not None
        snap1_id = done_ingest.snapshot_id

        repo_after_v1 = storage.repositories.get(ingest_job.repo_id or "")
        assert repo_after_v1 is not None
        assert repo_after_v1.active_snapshot_id == snap1_id

        # 2. Mutate repo and reindex -> snap2 active, snap1 preserved in DB & Chroma, BM25 evicted
        (repo_dir / "pkg" / "auth.py").write_text(
            "def render_invoice_v2(amount: int) -> int:\n    return amount * 2\n",
            encoding="utf-8",
        )
        reindex_job = service.reindex(repo_after_v1.id)
        done_reindex = service.wait_for_job(reindex_job.id)
        assert done_reindex.status == JobStatus.SUCCEEDED
        snap2_id = done_reindex.snapshot_id
        assert snap2_id is not None and snap2_id != snap1_id

        repo_after_v2 = storage.repositories.get(repo_after_v1.id)
        assert repo_after_v2 is not None
        assert repo_after_v2.active_snapshot_id == snap2_id

        # Historical READY snap1 remains queryable via lazy BM25 reconstruction without mixing snap2
        hist_hits = service.retriever.search(snap1_id, "verify_token", limit=5)
        assert len(hist_hits) == 1
        assert hist_hits[0].chunk.snapshot_id == snap1_id
        assert "verify_token" in hist_hits[0].chunk.text

        v2_hits = service.retriever.search(snap2_id, "render_invoice_v2", limit=5)
        assert len(v2_hits) == 1
        assert v2_hits[0].chunk.snapshot_id == snap2_id

        # 3. Failed reindex preserves snap2 as active snapshot & cleans failed snap3 derived indexes
        for py in repo_dir.rglob("*.py"):
            py.unlink()
        (repo_dir / "pkg").rmdir()
        repo_dir.rmdir()

        fail_job = service.reindex(repo_after_v1.id)
        done_fail = service.wait_for_job(fail_job.id)
        assert done_fail.status == JobStatus.FAILED
        repo_after_fail = storage.repositories.get(repo_after_v1.id)
        assert repo_after_fail is not None
        assert repo_after_fail.active_snapshot_id == snap2_id

        # 4. Public GitHub ingest records exact 40-char immutable commit SHA
        gh_job = service.submit(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/sample")
        )
        done_gh = service.wait_for_job(gh_job.id)
        assert done_gh.status == JobStatus.SUCCEEDED
        assert done_gh.snapshot_id is not None
        gh_snap = storage.snapshots.get(done_gh.snapshot_id)
        assert gh_snap is not None
        assert gh_snap.revision == TEST_REPO_SHA

        # 5. Repository deletion cleans all snapshots (DB + Chroma) & preserves completed DELETE job
        del_job = service.delete_repository(repo_after_v1.id)
        done_del = service.wait_for_job(del_job.id)
        assert done_del.status == JobStatus.SUCCEEDED
        assert done_del.stage == JobStage.DELETING
        assert done_del.progress == 1.0
        assert done_del.repo_id is None
        assert done_del.snapshot_id is None

        assert storage.repositories.get(repo_after_v1.id) is None
        assert storage.snapshots.list_by_repo(repo_after_v1.id) == []
        assert storage.chunks.list_by_snapshot(snap1_id) == []
        assert storage.chunks.list_by_snapshot(snap2_id) == []
        assert vector_index.search(snap1_id, [1.0, 0.1, 0.2, 0.3], limit=5) == []
        assert vector_index.search(snap2_id, [0.1, 1.0, 0.5, 0.3], limit=5) == []

        persisted_del_job = storage.jobs.get(del_job.id)
        assert persisted_del_job is not None
        assert persisted_del_job.status == JobStatus.SUCCEEDED
        assert persisted_del_job.repo_id is None
    finally:
        service.shutdown()


def test_concurrency_bounds_conflict_guards_and_startup_recovery(
    storage: PostgresStorageBundle,
    tmp_path: Path,
) -> None:
    entered = threading.Event()
    gate = threading.Event()

    class _SlowReader:
        def read(self, source: RepoInput) -> list[FileCandidate]:
            entered.set()
            gate.wait(timeout=5.0)
            return [
                FileCandidate(
                    path="mod.py",
                    content="def hello():\n    return 'hi'\n",
                    content_hash="sha256:hello",
                    language="python",
                    line_count=2,
                )
            ]

    vector_index = ChromaVectorIndex(collection_name=f"col_conc_{new_entity_id()[:8]}")
    service = PostgresAnalysisService(
        storage=storage,
        local_reader=_SlowReader(),  # type: ignore[arg-type]
        github_reader=None,
        embedder=_FakeEmbedder(),
        vector_index=vector_index,
        llm_provider=_FakeLLMProvider(),
        max_concurrent_jobs=1,
        max_queued_jobs=1,
    )
    job1: Job | None = None
    job2: Job | None = None
    try:
        job1 = service.submit(RepoInput(kind=RepoSourceKind.LOCAL, location="repo_one"))
        assert entered.wait(timeout=5.0)

        # Same repo conflict while job1 is running
        with pytest.raises(ConflictError):
            service.reindex(job1.repo_id or "")

        # Occupy queue slot #1
        job2 = service.submit(RepoInput(kind=RepoSourceKind.LOCAL, location="repo_two"))
        # Exceed queue capacity (max_queued_jobs=1)
        with pytest.raises(BudgetExceededError):
            service.submit(RepoInput(kind=RepoSourceKind.LOCAL, location="repo_three"))

        # Startup recovery refuses to clobber genuinely active in-process workers
        skipped = recover_on_startup(
            storage,
            vector_index,
            service.retriever._keyword_index,
            has_active_workers=service.has_active_workers,
        )
        assert skipped.skipped_due_to_active_workers is True
    finally:
        gate.set()
        if job1 is not None:
            service.wait_for_job(job1.id)
        if job2 is not None:
            service.wait_for_job(job2.id)
        service.shutdown()

    # Simulate crashed process left-overs in DB and verify idempotent recover_on_startup
    now = datetime.now(UTC)
    repo = storage.repositories.create(
        Repository(
            id=new_entity_id(),
            name="crashed-repo",
            source_kind=RepoSourceKind.LOCAL,
            source_location="crashed-repo",
            created_at=now,
        )
    )
    ready_snap = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="ready-1",
            status=SnapshotStatus.READY,
            parser_version="p05",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )
    storage.repositories.set_active_snapshot(repo.id, ready_snap.id)

    staging_snap = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="staging-crashed",
            status=SnapshotStatus.STAGING,
            parser_version="p05",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )
    file_row = SourceFile(
        id=new_entity_id(),
        snapshot_id=staging_snap.id,
        path="s.py",
        content="x = 1\n",
        content_hash="sha256:s",
        language="python",
        line_count=1,
    )
    storage.files.save_many([file_row])
    orphan_chunk = Chunk(
        id=new_entity_id(),
        snapshot_id=staging_snap.id,
        file_id=file_row.id,
        path="s.py",
        start_line=1,
        end_line=1,
        text="x = 1\n",
        content_hash="sha256:cs",
    )
    storage.chunks.save_many([orphan_chunk])
    vector_index.upsert(
        [orphan_chunk],
        [[0.1, 0.1, 0.2, 0.3]],
        EmbeddingConfigMetadata(
            model=_FakeEmbedder.model_name,
            revision=_FakeEmbedder.model_revision,
            dimension=_FakeEmbedder.dimension,
            normalize=True,
        ),
    )

    crashed_job = storage.jobs.create(
        Job(
            id=new_entity_id(),
            repo_id=repo.id,
            snapshot_id=staging_snap.id,
            kind=JobKind.REINDEX,
            status=JobStatus.RUNNING,
            stage=JobStage.EMBEDDING,
            progress=0.8,
            created_at=now,
            updated_at=now,
        )
    )

    rep1 = recover_on_startup(storage, vector_index, service.retriever._keyword_index)
    assert rep1.skipped_due_to_active_workers is False
    assert rep1.interrupted_jobs_failed >= 1
    assert staging_snap.id in rep1.staging_snapshots_failed
    assert staging_snap.id in rep1.cleaned_derived_snapshots

    # Prior active READY snapshot untouched; crashed job and staging snapshot FAILED
    assert storage.repositories.get(repo.id).active_snapshot_id == ready_snap.id  # type: ignore[union-attr]
    assert storage.snapshots.get(staging_snap.id).status == SnapshotStatus.FAILED  # type: ignore[union-attr]
    failed_job = storage.jobs.get(crashed_job.id)
    assert failed_job is not None and failed_job.status == JobStatus.FAILED
    assert failed_job.error_code == "INTERRUPTED_ON_RESTART"
    assert vector_index.search(staging_snap.id, [0.1, 0.1, 0.2, 0.3], limit=5) == []

    # Second call is idempotent
    rep2 = recover_on_startup(storage, vector_index, service.retriever._keyword_index)
    assert rep2.interrupted_jobs_failed == 0
    assert rep2.staging_snapshots_failed == ()

    # Interrupted DELETING state recovery blocks partial snapshot & allows retryable deletion
    del_repo = storage.repositories.create(
        Repository(
            id=new_entity_id(),
            name="interrupted-delete",
            source_kind=RepoSourceKind.LOCAL,
            source_location="interrupted-delete",
            created_at=now,
        )
    )
    del_snap = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=del_repo.id,
            revision="del-rev",
            status=SnapshotStatus.READY,
            parser_version="p05",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )
    storage.repositories.set_active_snapshot(del_repo.id, del_snap.id)
    storage.prepare_repository_deletion(del_repo.id)
    interrupted_del_job = storage.jobs.create(
        Job(
            id=new_entity_id(),
            repo_id=del_repo.id,
            snapshot_id=None,
            kind=JobKind.DELETE,
            status=JobStatus.RUNNING,
            stage=JobStage.DELETING,
            progress=0.4,
            created_at=now,
            updated_at=now,
        )
    )

    rep3 = recover_on_startup(storage, vector_index, service.retriever._keyword_index)
    assert rep3.interrupted_jobs_failed == 1
    assert rep3.deleting_snapshots_failed == 1
    assert storage.repositories.get(del_repo.id).active_snapshot_id is None  # type: ignore[union-attr]
    assert storage.snapshots.get(del_snap.id).status == SnapshotStatus.FAILED  # type: ignore[union-attr]
    with pytest.raises(SnapshotNotReadyError):
        service.retriever.search(del_snap.id, "anything", 5)

    # Retry deletion succeeds cleanly and keeps detached DELETE job SUCCEEDED
    retry_service = PostgresAnalysisService(
        storage=storage,
        local_reader=_SlowReader(),  # type: ignore[arg-type]
        github_reader=None,
        embedder=_FakeEmbedder(),
        vector_index=vector_index,
        llm_provider=_FakeLLMProvider(),
    )
    try:
        retry_del_job = retry_service.delete_repository(del_repo.id)
        done_retry = retry_service.wait_for_job(retry_del_job.id)
        assert done_retry.status == JobStatus.SUCCEEDED
        assert done_retry.repo_id is None
        assert storage.jobs.get(interrupted_del_job.id) is not None
        assert storage.jobs.get(interrupted_del_job.id).repo_id is None  # type: ignore[union-attr]
    finally:
        retry_service.shutdown()
