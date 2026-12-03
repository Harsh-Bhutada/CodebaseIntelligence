"""
Purpose:
    End-to-end integration tests for Phase 04 IntegratedAnalysisEngine verifying AST
    parsing, SymbolAwareChunker, StaticGraphBuilder, NetworkXGraphQuery, Chroma +
    BM25 dual indexing, HybridRetriever, grounded RAG citations, mixed malformed/valid
    file handling, partial-failure compensating cleanup, cleanup-failure tracking,
    and reindex snapshot isolation/retention.

Coverage:
    - Full integrated pipeline on phase02_python_repo (AST, graph, hybrid RAG, filters).
    - Mixed repository with syntax-error Python file (ParseDiagnostic + BaselineLineChunker
      fallback) alongside healthy parsed/graphed files.
    - Unrecoverable failures in embedder, vector index, keyword index, and graph builder.
    - First-analysis failure (no prior active snapshot) and failed reindex preserving prior
      READY active_snapshot_id.
    - Cleanup failure handling preserving original error and marking cleanup_succeeded=False.
    - Successful reindex switching active_snapshot_id, retaining historical READY snapshot,
      and preventing cross-snapshot mixing.
    - Rejection of queries on FAILED or STAGING snapshots (SnapshotNotReadyError).

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with chromadb and networkx installed.

Working Directory:
    <repo-root>/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/integration/test_integrated_analysis.py -v

Expected Results:
    All tests pass with exit code 0 offline using deterministic fakes.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import chromadb
import pytest

from app.contracts.models import (
    Chunk,
    EdgeKind,
    EmbeddingConfigMetadata,
    EntityId,
    LLMMessage,
    LLMResult,
    SearchFilters,
    SnapshotStatus,
    SymbolKind,
    ToolDefinition,
    new_entity_id,
)
from app.core.errors import SnapshotNotReadyError
from app.graph.builder import StaticGraphBuilder
from app.ingestion.local import LocalRepositoryReader
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.analysis_engine import IntegratedAnalysisEngine
from app.storage.memory import InMemoryStorageBundle

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class _DeterministicOfflineEmbedder:
    model_name = "BAAI/bge-small-en-v1.5"
    model_revision = ""
    dimension = 4
    normalize = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            raw = [
                1.0 if ("auth" in lowered or "token" in lowered or "username" in lowered) else 0.1,
                1.0 if ("normalize" in lowered or "serialize" in lowered) else 0.1,
                1.0 if ("ping" in lowered or "pong" in lowered or "cycle" in lowered) else 0.1,
                1.0 if ("v2" in lowered or "updated" in lowered) else 0.1,
            ]
            norm = math.sqrt(sum(v * v for v in raw)) or 1.0
            vectors.append([v / norm for v in raw])
        return vectors


class _SnippetCitingFakeLLM:
    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        _ = (tools, response_schema)
        user_msg = messages[-1].content
        if "kubernetes" in user_msg.lower():
            return LLMResult(
                text=json.dumps(
                    {
                        "answer": "No Kubernetes configuration exists.",
                        "citations": [],
                        "insufficient_evidence": True,
                    }
                )
            )
        match = re.search(
            r'<snippet chunk_id="([^"]+)" path="([^"]+)" start_line="(\d+)" end_line="(\d+)">',
            user_msg,
        )
        assert match is not None
        chunk_id, path, start_s, end_s = match.groups()
        return LLMResult(
            text=json.dumps(
                {
                    "answer": f"Found implementation in {path}.",
                    "citations": [
                        {
                            "chunk_id": chunk_id,
                            "start_line": int(start_s),
                            "end_line": int(end_s),
                        }
                    ],
                    "insufficient_evidence": False,
                }
            )
        )


def _build_engine(
    root_path: Path,
    *,
    embedder: Any = None,
    vector_index: Any = None,
    keyword_index: Any = None,
    graph_builder: Any = None,
    storage: InMemoryStorageBundle | None = None,
) -> IntegratedAnalysisEngine:
    return IntegratedAnalysisEngine.create_in_memory(
        reader=LocalRepositoryReader(allowed_roots=[root_path]),
        parser=PythonASTParser(),
        chunker=SymbolAwareChunker(),
        graph_builder=graph_builder or StaticGraphBuilder(),
        embedder=embedder or _DeterministicOfflineEmbedder(),
        vector_index=vector_index
        or ChromaVectorIndex(
            client=chromadb.EphemeralClient(),
            collection_name=f"p04_{new_entity_id()}",
        ),
        keyword_index=keyword_index or InMemoryBM25KeywordIndex(),
        llm_provider=_SnippetCitingFakeLLM(),
        storage=storage,
    )


def test_full_integrated_pipeline_ast_graph_hybrid_and_rag() -> None:
    engine = _build_engine(FIXTURES_DIR)
    res = engine.ingest_local("phase02_python_repo", allow_external_llm=True)

    assert res.snapshot.status == SnapshotStatus.READY
    assert res.repository.active_snapshot_id == res.snapshot.id
    assert len(res.symbols) >= 8
    assert any(c.symbol_id is not None for c in res.chunks)
    assert any(e.kind == EdgeKind.CALLS for e in res.graph.edges)

    # Filtered search by symbol_kind works end-to-end via InMemorySymbolStore
    class_hits = engine.search(
        res.snapshot.id,
        "AuthService",
        limit=5,
        filters=SearchFilters(symbol_kind=SymbolKind.CLASS),
    )
    assert len(class_hits) >= 1
    assert class_hits[0].chunk.path == "pkg/core/auth_service.py"

    fn_hits = engine.search(
        res.snapshot.id,
        "normalize_name",
        limit=5,
        filters=SearchFilters(symbol_kind=SymbolKind.FUNCTION),
    )
    assert len(fn_hits) >= 1
    assert fn_hits[0].chunk.path == "pkg/shared/utils.py"

    # Graph query works on READY snapshot
    graph = engine.get_graph(res.snapshot.id)
    assert len(graph.nodes) == len(res.files) + len(res.symbols)

    # Grounded RAG answer preserves path and 1-based line bounds
    answer = engine.ask(res.snapshot.id, "How does authenticate validate username?")
    assert answer.insufficient_evidence is False
    assert answer.citations[0].path == "pkg/core/auth_service.py"
    assert 1 <= answer.citations[0].start_line <= answer.citations[0].end_line

    # Abstention on out-of-scope question
    abstained = engine.ask(res.snapshot.id, "Where is Kubernetes deployed?")
    assert abstained.insufficient_evidence is True
    assert abstained.citations == []


def test_mixed_valid_and_malformed_python_files_fallback_and_diagnostics(tmp_path: Path) -> None:
    repo = tmp_path / "mixed_repo"
    repo.mkdir()
    (repo / "healthy.py").write_text(
        "def healthy_helper(x: int) -> int:\n    return x * 2\n",
        encoding="utf-8",
    )
    (repo / "broken_draft.py").write_text(
        "def broken_draft_fn(:\n    fallback_token = 42\n",
        encoding="utf-8",
    )

    engine = _build_engine(tmp_path)
    res = engine.ingest_local("mixed_repo")

    assert res.snapshot.status == SnapshotStatus.READY
    assert any(
        d.path == "broken_draft.py" and d.severity == "error" for d in res.diagnostics
    )
    assert any(s.qualified_name == "healthy.healthy_helper" for s in res.symbols)
    # Malformed file fell back to BaselineLineChunker (symbol_id=None) and remains searchable
    hits = engine.search(res.snapshot.id, "fallback_token", limit=5)
    assert any(h.chunk.path == "broken_draft.py" and h.chunk.symbol_id is None for h in hits)


@pytest.mark.parametrize("failing_stage", ["graph", "keyword", "embedder", "vector"])
def test_pipeline_failure_marks_failed_cleans_up_and_preserves_prior_snapshot(
    tmp_path: Path, failing_stage: str
) -> None:
    repo = tmp_path / "fail_repo"
    repo.mkdir()
    (repo / "mod.py").write_text("def initial_symbol():\n    return 1\n", encoding="utf-8")

    storage = InMemoryStorageBundle()
    v_index = ChromaVectorIndex(
        client=chromadb.EphemeralClient(),
        collection_name=f"fail_{new_entity_id()}",
    )
    k_index = InMemoryBM25KeywordIndex()

    class _ToggleGraphBuilder(StaticGraphBuilder):
        fail = False

        def build(self, snapshot_id: EntityId, files: Any, parse_results: Any) -> Any:
            if self.fail:
                raise RuntimeError("graph build failure")
            return super().build(snapshot_id, files, parse_results)

    class _ToggleEmbedder(_DeterministicOfflineEmbedder):
        fail = False

        def embed(self, texts: list[str]) -> list[list[float]]:
            if self.fail:
                raise RuntimeError("embedder failure")
            return super().embed(texts)

    class _ToggleKeywordIndex(InMemoryBM25KeywordIndex):
        fail = False

        def index_chunks(self, snapshot_id: EntityId, chunks: Sequence[Chunk]) -> None:
            if self.fail:
                raise RuntimeError("keyword failure")
            super().index_chunks(snapshot_id, chunks)

    class _ToggleVectorIndex:
        fail = False

        def __init__(self, inner: ChromaVectorIndex) -> None:
            self._inner = inner

        def upsert(
            self,
            chunks: Sequence[Chunk],
            vectors: Sequence[Sequence[float]],
            embedding_config: EmbeddingConfigMetadata,
        ) -> None:
            if self.fail:
                raise RuntimeError("vector upsert failure")
            self._inner.upsert(chunks, vectors, embedding_config)

        def search(self, snapshot_id: EntityId, vector: Sequence[float], limit: int) -> Any:
            return self._inner.search(snapshot_id, vector, limit)

        def delete_snapshot(self, snapshot_id: EntityId) -> None:
            self._inner.delete_snapshot(snapshot_id)

    gb = _ToggleGraphBuilder()
    emb = _ToggleEmbedder()
    kw = _ToggleKeywordIndex()
    vi = _ToggleVectorIndex(v_index)

    engine = _build_engine(
        tmp_path,
        embedder=emb,
        vector_index=vi,
        keyword_index=kw,
        graph_builder=gb,
        storage=storage,
    )

    # First run succeeds
    first = engine.ingest_local("fail_repo", allow_external_llm=True)
    assert first.repository.active_snapshot_id == first.snapshot.id

    # Modify file and trigger controlled failure during reindex
    (repo / "mod.py").write_text("def second_broken_run():\n    return 2\n", encoding="utf-8")
    if failing_stage == "graph":
        gb.fail = True
    elif failing_stage == "keyword":
        kw.fail = True
    elif failing_stage == "embedder":
        emb.fail = True
    else:
        vi.fail = True

    with pytest.raises(RuntimeError):
        engine.reindex(first.repository.id)

    # Restore injected doubles so post-failure queries can verify prior snapshot health.
    gb.fail = False
    emb.fail = False
    kw.fail = False
    vi.fail = False

    # Prior READY snapshot remains active and unaffected
    repo_after = storage.repositories.get(first.repository.id)
    assert repo_after is not None
    assert repo_after.active_snapshot_id == first.snapshot.id

    snaps = storage.snapshots.list_by_repo(first.repository.id)
    assert len(snaps) == 2
    failed_snap = [s for s in snaps if s.id != first.snapshot.id][0]
    assert failed_snap.status == SnapshotStatus.FAILED

    failure_rec = engine.get_failure_record(failed_snap.id)
    assert failure_rec is not None
    assert failure_rec.cleanup_succeeded is True

    # Failed snapshot cannot be queried; compensated BM25/Chroma entries are empty
    with pytest.raises(SnapshotNotReadyError):
        engine.search(failed_snap.id, "second_broken_run")
    assert k_index.search(failed_snap.id, "second_broken_run", limit=5) == []
    assert v_index.search(failed_snap.id, [1.0, 0.1, 0.1, 0.1], limit=5) == []
    assert engine.search(first.snapshot.id, "initial_symbol")[0].chunk.path == "mod.py"


def test_first_analysis_failure_and_cleanup_failure_tracking(tmp_path: Path) -> None:
    repo = tmp_path / "first_fail"
    repo.mkdir()
    (repo / "a.py").write_text("def only_first():\n    return 1\n", encoding="utf-8")

    storage = InMemoryStorageBundle()

    class _ExplodingVectorIndex:
        def upsert(self, chunks: object, vectors: object, embedding_config: object) -> None:
            _ = (chunks, vectors, embedding_config)
            raise RuntimeError("original vector failure")

        def search(self, snapshot_id: EntityId, vector: Sequence[float], limit: int) -> list[Any]:
            _ = (snapshot_id, vector, limit)
            return []

        def delete_snapshot(self, snapshot_id: EntityId) -> None:
            _ = snapshot_id
            raise OSError("cleanup disk error")

    engine = _build_engine(tmp_path, vector_index=_ExplodingVectorIndex(), storage=storage)
    with pytest.raises(RuntimeError, match="original vector failure"):
        engine.ingest_local("first_fail")

    repos, _ = storage.repositories.list_paginated(10, 0)
    assert len(repos) == 1
    assert repos[0].active_snapshot_id is None
    snaps = storage.snapshots.list_by_repo(repos[0].id)
    assert len(snaps) == 1 and snaps[0].status == SnapshotStatus.FAILED

    rec = engine.get_failure_record(snaps[0].id)
    assert rec is not None
    assert rec.error_message == "original vector failure"
    assert rec.cleanup_attempted is True
    assert rec.cleanup_succeeded is False
    assert any("cleanup disk error" in msg for msg in rec.cleanup_errors)

    with pytest.raises(SnapshotNotReadyError):
        engine.search(snaps[0].id, "only_first")


def test_successful_reindex_switches_active_and_retains_historical_isolation(
    tmp_path: Path,
) -> None:
    repo_dir = tmp_path / "reindexed_repo"
    shutil.copytree(FIXTURES_DIR / "sample_python_repo", repo_dir)

    storage = InMemoryStorageBundle()
    engine = _build_engine(tmp_path, storage=storage)

    res_v1 = engine.ingest_local("reindexed_repo", allow_external_llm=True)
    snap_v1 = res_v1.snapshot.id

    # Update repository content on disk and reindex
    (repo_dir / "app" / "v2_feature.py").write_text(
        "def v2_updated_endpoint():\n    return 'v2'\n",
        encoding="utf-8",
    )
    res_v2 = engine.reindex(res_v1.repository.id)
    snap_v2 = res_v2.snapshot.id

    assert snap_v1 != snap_v2
    assert res_v2.repository.active_snapshot_id == snap_v2
    v1_stored = storage.snapshots.get(snap_v1)
    v2_stored = storage.snapshots.get(snap_v2)
    assert v1_stored is not None and v1_stored.status == SnapshotStatus.READY
    assert v2_stored is not None and v2_stored.status == SnapshotStatus.READY

    # Cross-snapshot non-mixing: v1 never sees v2_updated_endpoint; v2 finds it
    v1_hits = engine.search(snap_v1, "v2_updated_endpoint", limit=5)
    assert all(h.chunk.snapshot_id == snap_v1 for h in v1_hits)
    assert all(h.chunk.path != "app/v2_feature.py" for h in v1_hits)
    v2_hits = engine.search(snap_v2, "v2_updated_endpoint", limit=5)
    assert v2_hits[0].chunk.path == "app/v2_feature.py"
    assert v2_hits[0].chunk.snapshot_id == snap_v2


def test_engine_splits_token_dense_chunks_within_embedder_limit(tmp_path: Path) -> None:
    """Dense chunks below max_chunk_chars but exceeding max_input_tokens must sub-split."""
    repo_dir = tmp_path / "dense_repo"
    repo_dir.mkdir()
    # Multi-line dense config-like content + single dense long line under 1500 chars each
    multiline = "\n".join([f"url_{i} = 'https://docs.example.org/p/{i}/ref'" for i in range(12)])
    long_line = "token_val = '" + ("ab_cd_ef_" * 30) + "'"
    (repo_dir / "dense_conf.py").write_text(f"{multiline}\n{long_line}\n", encoding="utf-8")

    class _StrictTokenEmbedder(_DeterministicOfflineEmbedder):
        max_input_tokens = 20

        @staticmethod
        def count_tokens(text: str) -> int:
            # Approximate subword density where punctuation/underscores multiply token count.
            normalized = text.replace("_", " ").replace("/", " ").replace(":", " ")
            return len(normalized.split()) + 2

        def embed(self, texts: list[str]) -> list[list[float]]:
            for t in texts:
                if self.count_tokens(t) > self.max_input_tokens:
                    raise ValueError("Exceeded strict embedder token limit!")
            return super().embed(texts)

    storage = InMemoryStorageBundle()
    engine = _build_engine(tmp_path, embedder=_StrictTokenEmbedder(), storage=storage)
    res = engine.ingest_local("dense_repo", allow_external_llm=False)

    assert res.snapshot.status == SnapshotStatus.READY
    assert len(res.chunks) >= 3
    assert all(_StrictTokenEmbedder.count_tokens(ch.text) <= 20 for ch in res.chunks)
    assert all(ch.start_line >= 1 and ch.end_line >= ch.start_line for ch in res.chunks)
