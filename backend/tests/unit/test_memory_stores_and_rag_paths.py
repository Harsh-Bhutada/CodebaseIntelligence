"""
Purpose:
    Verify InMemorySymbolStore and InMemoryGraphStore protocol conformance,
    strict snapshot isolation, defensive copy behavior, and both retrieval paths
    on BaselineRAGOrchestrator (legacy vector_index path vs injected Retriever path).

Coverage:
    - SymbolStore and GraphStore runtime_checkable conformance.
    - Cross-snapshot isolation in InMemorySymbolStore via FileStore join.
    - InMemoryGraphStore snapshot mismatch rejection and missing snapshot/node semantics.
    - BaselineRAGOrchestrator with retriever=None vs retriever=<Retriever>.
    - Unexpected failures in injected Retriever propagate without silent fallback.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with networkx installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_memory_stores_and_rag_paths.py -v

Expected Results:
    All tests pass with exit code 0 offline.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import chromadb
import pytest

from app.contracts.models import (
    Chunk,
    EmbeddingConfigMetadata,
    EntityId,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    ImportRef,
    LLMMessage,
    LLMResult,
    Repository,
    RepoSourceKind,
    RetrievalMethod,
    SearchFilters,
    SearchHit,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    Symbol,
    SymbolKind,
    ToolDefinition,
    new_entity_id,
)
from app.contracts.protocols import GraphQuery, GraphStore, SymbolStore
from app.core.errors import InvalidInputError, NotFoundError
from app.intelligence.baseline_rag import BaselineRAGOrchestrator
from app.retrieval.vector_index import ChromaVectorIndex
from app.storage.memory import InMemoryGraphStore, InMemoryStorageBundle


class _FakeEmbedder:
    model_name = "BAAI/bge-small-en-v1.5"
    model_revision = ""
    dimension = 4

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class _StubLLM:
    def __init__(self, chunk: Chunk) -> None:
        self._chunk = chunk

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        _ = (messages, tools, response_schema)
        return LLMResult(
            text=json.dumps(
                {
                    "answer": "Verified via chunk.",
                    "citations": [
                        {
                            "chunk_id": self._chunk.id,
                            "start_line": self._chunk.start_line,
                            "end_line": self._chunk.end_line,
                        }
                    ],
                    "insufficient_evidence": False,
                }
            )
        )


def test_in_memory_symbol_and_graph_store_isolation() -> None:
    bundle = InMemoryStorageBundle()
    assert isinstance(bundle.symbols, SymbolStore)
    assert isinstance(bundle.graphs, GraphStore)
    assert isinstance(bundle.graphs, GraphQuery)

    snap_a = new_entity_id()
    snap_b = new_entity_id()
    f_a = SourceFile(
        id=new_entity_id(),
        snapshot_id=snap_a,
        path="a.py",
        content="def alpha():\n    pass\n",
        content_hash="sha256:a",
        language="python",
        line_count=2,
    )
    f_b = SourceFile(
        id=new_entity_id(),
        snapshot_id=snap_b,
        path="b.py",
        content="def beta():\n    pass\n",
        content_hash="sha256:b",
        language="python",
        line_count=2,
    )
    bundle.files.save_many([f_a, f_b])

    sym_a = Symbol(
        id=new_entity_id(),
        file_id=f_a.id,
        qualified_name="a.alpha",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=2,
    )
    sym_b = Symbol(
        id=new_entity_id(),
        file_id=f_b.id,
        qualified_name="b.beta",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=2,
    )
    imp_a = ImportRef(file_id=f_a.id, module="os", line=1)
    bundle.symbols.save_many([sym_a, sym_b], [imp_a])

    assert bundle.symbols.get(snap_a, sym_a.id) == sym_a
    assert bundle.symbols.get(snap_a, sym_b.id) is None
    listed_a, total_a = bundle.symbols.list_by_snapshot(snap_a, None, limit=10, offset=0)
    assert total_a == 1 and listed_a[0].id == sym_a.id
    assert len(bundle.symbols.list_imports_by_file(f_a.id)) == 1

    # Graph store snapshot mismatch rejection & defensive isolation
    node_a = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_a,
        file_id=f_a.id,
        kind=GraphNodeKind.FILE,
        label="a.py",
    )
    with pytest.raises(InvalidInputError):
        bundle.graphs.save_graph(snap_b, GraphResult(nodes=[node_a]))

    raw_nodes = [node_a]
    bundle.graphs.save_graph(snap_a, GraphResult(nodes=raw_nodes))
    raw_nodes.clear()  # mutating caller list must not mutate stored graph
    loaded = bundle.graphs.load_graph(snap_a)
    assert len(loaded.nodes) == 1
    assert bundle.graphs.load_graph(snap_a, node_id=new_entity_id()) == GraphResult()
    with pytest.raises(NotFoundError):
        InMemoryGraphStore().load_graph(new_entity_id())


def test_orchestrator_supports_both_vector_and_injected_retriever_paths() -> None:
    bundle = InMemoryStorageBundle()
    now = datetime.now(UTC)
    repo_id = new_entity_id()
    snap_id = new_entity_id()
    bundle.repositories.create(
        Repository(
            id=repo_id,
            name="demo",
            source_kind=RepoSourceKind.LOCAL,
            source_location="demo",
            allow_external_llm=True,
            active_snapshot_id=snap_id,
            created_at=now,
        )
    )
    bundle.snapshots.create(
        Snapshot(
            id=snap_id,
            repo_id=repo_id,
            revision="r1",
            status=SnapshotStatus.READY,
            parser_version="p1",
            embedding_model="BAAI/bge-small-en-v1.5",
            embedding_dimension=4,
            created_at=now,
        )
    )
    chunk = Chunk(
        id=new_entity_id(),
        snapshot_id=snap_id,
        file_id=new_entity_id(),
        path="app/auth.py",
        start_line=1,
        end_line=3,
        text="def verify():\n    return True",
        symbol_id=None,
        content_hash="sha256:c",
    )
    v_index = ChromaVectorIndex(client=chromadb.EphemeralClient(), collection_name=new_entity_id())
    v_index.upsert(
        [chunk],
        [[1.0, 0.0, 0.0, 0.0]],
        EmbeddingConfigMetadata(model="BAAI/bge-small-en-v1.5", dimension=4),
    )

    # 1. Legacy vector-only path (retriever=None)
    legacy_orch = BaselineRAGOrchestrator(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        embedder=_FakeEmbedder(),
        vector_index=v_index,
        llm_provider=_StubLLM(chunk),
    )
    ans_legacy = legacy_orch.answer(snap_id, "How does verify work?")
    assert ans_legacy.insufficient_evidence is False
    assert ans_legacy.citations[0].chunk_id == chunk.id

    # 2. Injected Retriever path
    class _SpyRetriever:
        def __init__(self) -> None:
            self.called = False

        def search(
            self,
            sid: EntityId,
            query: str,
            limit: int,
            filters: SearchFilters | None = None,
        ) -> list[SearchHit]:
            _ = (sid, query, limit, filters)
            self.called = True
            return [SearchHit(chunk=chunk, score=0.5, retrieval_method=RetrievalMethod.HYBRID)]

    spy = _SpyRetriever()
    hybrid_orch = BaselineRAGOrchestrator(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        embedder=_FakeEmbedder(),
        vector_index=v_index,
        retriever=spy,
        llm_provider=_StubLLM(chunk),
    )
    ans_hybrid = hybrid_orch.answer(snap_id, "How does verify work?")
    assert spy.called is True
    assert ans_hybrid.citations[0].chunk_id == chunk.id

    # 3. Failing injected Retriever must propagate without falling back to vector_index
    class _BrokenRetriever:
        def search(
            self,
            sid: EntityId,
            query: str,
            limit: int,
            filters: SearchFilters | None = None,
        ) -> list[SearchHit]:
            _ = (sid, query, limit, filters)
            raise RuntimeError("hybrid backend failure")

    broken_orch = BaselineRAGOrchestrator(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        embedder=_FakeEmbedder(),
        vector_index=v_index,
        retriever=_BrokenRetriever(),
        llm_provider=_StubLLM(chunk),
    )
    with pytest.raises(RuntimeError, match="hybrid backend failure"):
        broken_orch.answer(snap_id, "How does verify work?")
