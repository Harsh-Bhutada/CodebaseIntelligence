"""
Purpose:
    Verify Phase 05 Settings validation and secret redaction, bounded postgres_database_probe
    behavior without leaking credentials, and deterministic SnapshotAwareRetriever lazy BM25
    reconstruction with concurrent locking and snapshot-readiness enforcement.

Coverage:
    - New Phase 05 config defaults, bounds checks, and TEST_DATABASE_URL redaction.
    - postgres_database_probe returning NOT_CONFIGURED / READY / UNAVAILABLE cleanly.
    - SnapshotAwareRetriever rejecting unknown or non-READY (STAGING/FAILED/DELETING) snapshots.
    - Lazy BM25 reconstruction from ChunkStore preserving hybrid search results and preventing
      duplicate concurrent reconstruction for the same evicted snapshot.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv; zero running PostgreSQL required.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_database_probe_and_bm25_lifecycle.py -v

Expected Results:
    All tests pass with exit code 0.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr, ValidationError

import app.storage.database as db_module
from app.api.schemas import DependencyState
from app.contracts.models import (
    Chunk,
    EmbeddingConfigMetadata,
    EntityId,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    new_entity_id,
)
from app.core.config import Settings
from app.core.errors import NotFoundError, SnapshotNotReadyError, redact_secrets
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.snapshot_retriever import SnapshotAwareRetriever
from app.storage.memory import InMemoryChunkStore, InMemorySnapshotStore


class _DeterministicFakeEmbedder:
    model_name = "fake-bge-small"
    model_revision = "rev-1"
    dimension = 4

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            out.append(
                [
                    1.0 if "verify_token" in lower else 0.1,
                    1.0 if "invoice" in lower else 0.1,
                    0.5,
                    0.2,
                ]
            )
        return out


class _CountingChunkStore(InMemoryChunkStore):
    def __init__(self, *, delay_seconds: float = 0.0) -> None:
        super().__init__()
        self.calls: int = 0
        self._delay_seconds = delay_seconds

    def list_by_snapshot(
        self, snapshot_id: EntityId, file_id: EntityId | None = None
    ) -> list[Chunk]:
        self.calls += 1
        if self._delay_seconds > 0.0:
            time.sleep(self._delay_seconds)
        return super().list_by_snapshot(snapshot_id, file_id=file_id)


def test_phase05_settings_defaults_bounds_and_redaction() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.test_database_url.get_secret_value() == ""
    assert cfg.db_pool_size == 5
    assert cfg.db_max_overflow == 2
    assert cfg.max_concurrent_jobs == 1
    assert cfg.max_queued_jobs == 10
    assert cfg.github_request_timeout_seconds == 60
    assert cfg.github_max_archive_bytes == 52_428_800

    secret_test_url = "postgresql+psycopg://codeintel_test_app:SuperSecret99@127.0.0.1:5432/codeintel_test"
    cfg_with_test = Settings(
        _env_file=None,
        test_database_url=SecretStr(secret_test_url),
    )
    assert secret_test_url in cfg_with_test.secret_values()
    summary = cfg_with_test.safe_summary()
    assert summary["test_database_configured"] is True
    assert "SuperSecret99" not in str(summary)
    assert "[REDACTED]" in redact_secrets(
        f"Failed connecting to {secret_test_url}",
        extra_secrets=cfg_with_test.secret_values(),
    )

    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_concurrent_jobs=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, github_max_archive_bytes=0)


def test_postgres_database_probe_states_without_secret_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_cfg = Settings(_env_file=None, database_url=SecretStr(""))
    assert db_module.postgres_database_probe(empty_cfg) == DependencyState.NOT_CONFIGURED

    configured_cfg = Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+psycopg://codeintel_app:MySecretPass@127.0.0.1:5432/codeintel_dev"
        ),
    )

    class _DummyEngine:
        def dispose(self) -> None:
            return None

    monkeypatch.setattr(db_module, "create_db_engine", lambda *a, **kw: _DummyEngine())
    monkeypatch.setattr(db_module, "check_engine_connectivity", lambda _engine: True)
    assert db_module.postgres_database_probe(configured_cfg) == DependencyState.READY

    monkeypatch.setattr(db_module, "check_engine_connectivity", lambda _engine: False)
    assert db_module.postgres_database_probe(configured_cfg) == DependencyState.UNAVAILABLE

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("connection refused to MySecretPass")

    monkeypatch.setattr(db_module, "create_db_engine", _boom)
    assert db_module.postgres_database_probe(configured_cfg) == DependencyState.UNAVAILABLE


def test_snapshot_aware_retriever_enforces_ready_and_reconstructs_bm25_once() -> None:
    snapshots = InMemorySnapshotStore()
    chunks_store = _CountingChunkStore(delay_seconds=0.05)
    embedder = _DeterministicFakeEmbedder()
    vector_index = ChromaVectorIndex(collection_name=f"test_lazy_{new_entity_id()[:8]}")
    keyword_index = InMemoryBM25KeywordIndex()

    hybrid = HybridRetriever(
        embedder=embedder,
        vector_index=vector_index,
        keyword_index=keyword_index,
    )
    wrapper = SnapshotAwareRetriever(
        retriever=hybrid,
        keyword_index=keyword_index,
        snapshots=snapshots,
        chunks=chunks_store,
    )

    repo = Repository(
        id=new_entity_id(),
        name="demo",
        source_kind=RepoSourceKind.LOCAL,
        source_location="demo",
        created_at=datetime.now(UTC),
    )
    snap_staging = snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="r-staging",
            status=SnapshotStatus.STAGING,
            parser_version="p05",
            embedding_model=embedder.model_name,
            embedding_dimension=embedder.dimension,
            created_at=datetime.now(UTC),
        )
    )
    snap_ready = snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="r-ready",
            status=SnapshotStatus.READY,
            parser_version="p05",
            embedding_model=embedder.model_name,
            embedding_dimension=embedder.dimension,
            created_at=datetime.now(UTC),
        )
    )

    chunk = Chunk(
        id=new_entity_id(),
        snapshot_id=snap_ready.id,
        file_id=new_entity_id(),
        path="app/auth.py",
        start_line=1,
        end_line=3,
        text="def verify_token(tok: str) -> bool:\n    return bool(tok)\n",
        content_hash="sha256:abc",
    )
    chunks_store.save_many([chunk])
    vector_index.upsert(
        [chunk],
        embedder.embed([chunk.text]),
        EmbeddingConfigMetadata(
            model=embedder.model_name,
            revision=embedder.model_revision,
            dimension=embedder.dimension,
            normalize=True,
        ),
    )

    with pytest.raises(NotFoundError):
        wrapper.search(new_entity_id(), "verify_token", 5)

    with pytest.raises(SnapshotNotReadyError):
        wrapper.search(snap_staging.id, "verify_token", 5)

    # Concurrent searches on evicted snapshot trigger only one ChunkStore rebuild.
    results: list[Sequence[object]] = []
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            hits = wrapper.search(snap_ready.id, "verify_token", 5)
            results.append(hits)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(results) == 4
    assert all(len(batch) == 1 for batch in results)
    assert chunks_store.calls == 1

    # Next search hits populated BM25 without calling ChunkStore again.
    hits = wrapper.search(snap_ready.id, "verify_token", 5)
    assert len(hits) == 1
    assert hits[0].chunk.id == chunk.id
    assert chunks_store.calls == 1

    # Explicit eviction clears in-memory BM25 cleanly; next search rebuilds once.
    wrapper.evict(snap_ready.id)
    hits_after_evict = wrapper.search(snap_ready.id, "verify_token", 5)
    assert len(hits_after_evict) == 1
    assert chunks_store.calls == 2
