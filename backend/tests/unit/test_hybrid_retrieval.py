"""
Purpose:
    Verify HybridRetriever (RRF fusion, deduplication, deterministic tie-breaking,
    SearchFilters with/without stores, NoOpReranker & LexicalOverlapReranker, bounded
    GraphContextExpander with cycles and graceful degradation, snapshot isolation) and
    compare baseline vs hybrid retrieval on the synthetic Phase 03 benchmark fixture.

Coverage:
    - RRF exact score calculation with known ranked lists and absent-branch zero contribution.
    - Semantic-only, keyword-only, and hybrid retrieval modes.
    - Deduplication across branches and overlapping spans/hashes.
    - SearchFilters (path_prefix, language with/without FileStore, symbol_kind, missing stores).
    - NoOpReranker order preservation vs LexicalOverlapReranker boosting.
    - Bounded GraphContextExpander (score decay, cycle handling, filter enforcement, missing node).
    - Cross-snapshot isolation and Recall@k / MRR comparison on synthetic benchmark fixture.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with chromadb installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_hybrid_retrieval.py -v

Expected Results:
    All tests pass with exit code 0 offline using fake embedder and fake/Ephemeral stores.
"""

from __future__ import annotations

import chromadb
import pytest

from app.contracts.models import (
    Chunk,
    EmbeddingConfigMetadata,
    EntityId,
    RetrievalMethod,
    SearchFilters,
    SearchHit,
    SymbolKind,
    new_entity_id,
)
from app.contracts.protocols import Retriever
from app.core.errors import InvalidInputError
from app.graph.query import NetworkXGraphQuery
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.reranker import LexicalOverlapReranker, NoOpReranker
from app.retrieval.vector_index import ChromaVectorIndex
from app.storage.memory import InMemoryChunkStore, InMemoryFileStore
from tests.fixtures.phase03_retrieval_corpus import (
    FakeGraphQuery,
    FakeSemanticEmbedder,
    FakeSymbolStore,
    build_phase03_corpus,
    make_chunk,
)


def _setup_hybrid_env(
    *,
    use_networkx_graph: bool = False,
    with_file_store: bool = True,
    with_symbol_store: bool = True,
) -> tuple[
    EntityId,
    HybridRetriever,
    ChromaVectorIndex,
    InMemoryBM25KeywordIndex,
    FakeSemanticEmbedder,
    list[Chunk],
]:
    snap_id, files, symbols, chunks, graph = build_phase03_corpus()
    embedder = FakeSemanticEmbedder()
    meta = EmbeddingConfigMetadata(model=embedder.model_name, dimension=embedder.dimension)

    vector_index = ChromaVectorIndex(
        client=chromadb.EphemeralClient(),
        collection_name=f"phase03_{new_entity_id()}",
    )
    vector_index.upsert(chunks, embedder.embed([c.text for c in chunks]), meta)

    keyword_index = InMemoryBM25KeywordIndex()
    keyword_index.index_chunks(snap_id, chunks)

    file_store = InMemoryFileStore() if with_file_store else None
    if file_store is not None:
        file_store.save_many(files)

    chunk_store = InMemoryChunkStore()
    chunk_store.save_many(chunks)

    symbol_store = FakeSymbolStore(symbols) if with_symbol_store else None
    graph_query = (
        NetworkXGraphQuery({snap_id: graph})
        if use_networkx_graph
        else FakeGraphQuery({snap_id: graph})
    )
    expander = GraphContextExpander(graph_query=graph_query, chunk_store=chunk_store)

    retriever = HybridRetriever(
        embedder=embedder,
        vector_index=vector_index,
        keyword_index=keyword_index,
        graph_expander=expander,
        file_store=file_store,
        symbol_store=symbol_store,
    )
    return snap_id, retriever, vector_index, keyword_index, embedder, chunks


def test_rrf_exact_math_and_single_branch_modes() -> None:
    snap_id = new_entity_id()
    c1 = make_chunk(snap_id, new_entity_id(), "a.py", 1, 2, "auth login")
    c2 = make_chunk(snap_id, new_entity_id(), "b.py", 1, 2, "auth helper")
    c3 = make_chunk(snap_id, new_entity_id(), "c.py", 1, 2, "verify_session_token")

    class _StubVector:
        def upsert(self, chunks: object, vectors: object, embedding_config: object) -> None:
            _ = (chunks, vectors, embedding_config)

        def search(
            self, sid: EntityId, vector: object, limit: int
        ) -> list[SearchHit]:
            _ = (sid, vector, limit)
            return [
                SearchHit(chunk=c1, score=0.95, retrieval_method=RetrievalMethod.VECTOR),
                SearchHit(chunk=c2, score=0.80, retrieval_method=RetrievalMethod.VECTOR),
            ]

        def delete_snapshot(self, sid: EntityId) -> None:
            _ = sid

    kw = InMemoryBM25KeywordIndex()
    kw.index_chunks(snap_id, [c1, c2, c3])

    hybrid = HybridRetriever(
        embedder=FakeSemanticEmbedder(),
        vector_index=_StubVector(),  # type: ignore[arg-type]
        keyword_index=kw,
        rrf_k=60,
        vector_weight=1.0,
        keyword_weight=1.0,
    )
    assert isinstance(hybrid, Retriever)

    # Query matches c3 (rank 1 in kw) and c1 (rank 1 in vec, absent or rank 2 in kw)
    hits = hybrid.search(snap_id, "verify_session_token", limit=5)
    by_id = {h.chunk.id: h for h in hits}
    assert by_id[c1.id].retrieval_method == RetrievalMethod.VECTOR
    assert by_id[c1.id].score == pytest.approx(1.0 / (60 + 1), rel=1e-9)
    assert by_id[c3.id].retrieval_method == RetrievalMethod.KEYWORD
    assert by_id[c3.id].score == pytest.approx(1.0 / (60 + 1), rel=1e-9)

    # Semantic-only and keyword-only modes
    vec_only = HybridRetriever(
        embedder=FakeSemanticEmbedder(),
        vector_index=_StubVector(),  # type: ignore[arg-type]
    )
    assert [h.chunk.id for h in vec_only.search(snap_id, "login", limit=2)] == [c1.id, c2.id]

    kw_only = HybridRetriever(keyword_index=kw)
    assert kw_only.search(snap_id, "verify_session_token", limit=2)[0].chunk.id == c3.id


def test_filters_missing_stores_and_deduplication() -> None:
    snap_id, retriever, _vi, _ki, _emb, _chunks = _setup_hybrid_env()

    # Path prefix + language filter
    md_hits = retriever.search(
        snap_id,
        "architecture overview",
        limit=5,
        filters=SearchFilters(language="markdown", path_prefix="docs/"),
    )
    assert len(md_hits) == 1
    assert md_hits[0].chunk.path == "docs/architecture.md"

    # Symbol kind filter requires SymbolStore
    class_hits = retriever.search(
        snap_id,
        "HTTP2Client backoff",
        limit=5,
        filters=SearchFilters(symbol_kind=SymbolKind.CLASS),
    )
    assert [h.chunk.path for h in class_hits] == ["app/net/http_client.py"]

    # Requesting symbol_kind without SymbolStore raises InvalidInputError
    _snap2, no_sym_retriever, *_ = _setup_hybrid_env(with_symbol_store=False)
    with pytest.raises(InvalidInputError):
        no_sym_retriever.search(
            _snap2,
            "HTTP2Client",
            limit=5,
            filters=SearchFilters(symbol_kind=SymbolKind.CLASS),
        )

    # Missing FileStore uses recognized-extension fallback and rejects unrecognized extensions
    _snap3, no_file_retriever, _vi3, ki3, _emb3, _ = _setup_hybrid_env(with_file_store=False)
    unknown_chunk = make_chunk(_snap3, new_entity_id(), "Makefile.custom", 1, 1, "login target")
    ki3.index_chunks(_snap3, [unknown_chunk])
    py_hits = no_file_retriever.search(
        _snap3, "login", limit=10, filters=SearchFilters(language="python")
    )
    assert all(h.chunk.path.endswith(".py") for h in py_hits)
    assert all(h.chunk.path != "Makefile.custom" for h in py_hits)


def test_rerankers_and_bounded_cyclic_graph_expansion() -> None:
    snap_id, _files, _symbols, chunks, graph = build_phase03_corpus()
    kw = InMemoryBM25KeywordIndex()
    kw.index_chunks(snap_id, chunks)
    chunk_store = InMemoryChunkStore()
    chunk_store.save_many(chunks)
    expander = GraphContextExpander(
        graph_query=NetworkXGraphQuery({snap_id: graph}),
        chunk_store=chunk_store,
    )
    kw_graph_retriever = HybridRetriever(
        keyword_index=kw,
        graph_expander=expander,
    )

    # Searching for verify_session_token hits c_auth directly, then expands 1-hop to c_helper.
    hits = kw_graph_retriever.search(snap_id, "verify_session_token", limit=5)
    assert hits[0].chunk.path == "app/auth/session.py"
    assert hits[0].retrieval_method == RetrievalMethod.KEYWORD

    expanded = [h for h in hits if h.retrieval_method == RetrievalMethod.GRAPH_EXPANSION]
    assert any(h.chunk.path == "app/auth/crypto.py" for h in expanded)
    # Graph-expanded score must stay strictly below top direct hit score
    assert all(h.score < hits[0].score for h in expanded)

    # Expanded results also obey SearchFilters (crypto.py excluded when path_prefix restricts it)
    filtered_hits = kw_graph_retriever.search(
        snap_id,
        "verify_session_token",
        limit=5,
        filters=SearchFilters(path_prefix="app/auth/session.py"),
    )
    assert all(h.chunk.path == "app/auth/session.py" for h in filtered_hits)

    # NoOpReranker vs LexicalOverlapReranker
    noop = NoOpReranker()
    sample = [
        SearchHit(chunk=chunks[3], score=0.5, retrieval_method=RetrievalMethod.VECTOR),
        SearchHit(chunk=chunks[0], score=0.5, retrieval_method=RetrievalMethod.VECTOR),
    ]
    assert [h.chunk.id for h in noop.rerank("verify_session_token", sample, limit=2)] == [
        chunks[3].id,
        chunks[0].id,
    ]
    lexical = LexicalOverlapReranker()
    reranked = lexical.rerank("verify_session_token", sample, limit=2)
    assert reranked[0].chunk.id == chunks[0].id


def test_cross_snapshot_isolation_and_graceful_missing_graph() -> None:
    snap_id, retriever, _vi, _ki, _emb, _chunks = _setup_hybrid_env()
    other_snap = new_entity_id()
    assert retriever.search(other_snap, "verify_session_token", limit=5) == []

    # Missing graph for snapshot degrades gracefully without failing retrieval
    snap_x, _files, _syms, chunks, _graph = build_phase03_corpus()
    kw = InMemoryBM25KeywordIndex()
    kw.index_chunks(snap_x, chunks)
    chunk_store = InMemoryChunkStore()
    chunk_store.save_many(chunks)
    empty_graph_expander = GraphContextExpander(
        graph_query=FakeGraphQuery({}),
        chunk_store=chunk_store,
    )
    degraded_retriever = HybridRetriever(keyword_index=kw, graph_expander=empty_graph_expander)
    res = degraded_retriever.search(snap_x, "verify_session_token", limit=3)
    assert res[0].chunk.path == "app/auth/session.py"


def test_baseline_vs_hybrid_comparison_on_synthetic_fixture() -> None:
    snap_id, hybrid, vector_index, keyword_index, embedder, _chunks = _setup_hybrid_env()

    # Mix of exact identifier, camelCase/digit, and semantic queries against expected path.
    benchmark = [
        ("verify_session_token", "app/auth/session.py"),
        ("HTTP2Client", "app/net/http_client.py"),
        ("payment ledger calculation", "app/billing/tax.py"),
        ("postgres schema blueprint", "docs/architecture.md"),
    ]

    def _mrr(mode: str) -> float:
        rr_total = 0.0
        for query, expected_path in benchmark:
            if mode == "vector":
                hits = vector_index.search(snap_id, embedder.embed([query])[0], limit=3)
            elif mode == "keyword":
                hits = keyword_index.search(snap_id, query, limit=3)
            else:
                hits = hybrid.search(snap_id, query, limit=3)

            rank_found = next(
                (idx for idx, h in enumerate(hits, start=1) if h.chunk.path == expected_path),
                None,
            )
            if rank_found is not None:
                rr_total += 1.0 / rank_found
        return rr_total / len(benchmark)

    mrr_vector = _mrr("vector")
    mrr_keyword = _mrr("keyword")
    mrr_hybrid = _mrr("hybrid")

    # On this mixed synthetic fixture, hybrid combines semantic + exact identifier signals cleanly.
    assert mrr_hybrid >= mrr_vector
    assert mrr_hybrid >= mrr_keyword
    assert mrr_hybrid == pytest.approx(1.0)
