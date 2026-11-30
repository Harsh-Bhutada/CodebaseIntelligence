"""Hybrid retriever combining vector, BM25 keyword, RRF, reranking, and graph expansion."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import PurePosixPath

from app.contracts.models import (
    Chunk,
    EntityId,
    RetrievalMethod,
    SearchFilters,
    SearchHit,
    SourceFile,
    Symbol,
)
from app.contracts.protocols import (
    Embedder,
    FileStore,
    KeywordIndex,
    SymbolStore,
    VectorIndex,
)
from app.core.errors import InvalidInputError
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.reranker import NoOpReranker, Reranker

_EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".md": "markdown",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
}


class HybridRetriever:
    """Snapshot-isolated Retriever using RRF, metadata filtering, reranking, and graph context."""

    def __init__(
        self,
        *,
        embedder: Embedder | None = None,
        vector_index: VectorIndex | None = None,
        keyword_index: KeywordIndex | None = None,
        reranker: Reranker | None = None,
        graph_expander: GraphContextExpander | None = None,
        file_store: FileStore | None = None,
        symbol_store: SymbolStore | None = None,
        rrf_k: int = 60,
        vector_weight: float = 1.0,
        keyword_weight: float = 1.0,
        candidate_multiplier: int = 3,
        max_candidates: int = 100,
    ) -> None:
        if (embedder is None) != (vector_index is None):
            raise InvalidInputError("embedder and vector_index must both be provided or both None.")
        if embedder is None and keyword_index is None:
            raise InvalidInputError(
                "At least one retrieval backend (vector or keyword) must be configured."
            )
        if rrf_k < 1:
            raise InvalidInputError("rrf_k must be >= 1.")
        if vector_weight < 0.0 or keyword_weight < 0.0:
            raise InvalidInputError("RRF weights must be >= 0.0.")
        if vector_weight == 0.0 and keyword_weight == 0.0:
            raise InvalidInputError("At least one RRF weight must be > 0.0.")
        if candidate_multiplier < 1 or max_candidates < 1:
            raise InvalidInputError("candidate_multiplier and max_candidates must be >= 1.")

        self._embedder = embedder
        self._vector_index = vector_index
        self._keyword_index = keyword_index
        self._reranker: Reranker = reranker or NoOpReranker()
        self._graph_expander = graph_expander
        self._file_store = file_store
        self._symbol_store = symbol_store
        self._rrf_k = rrf_k
        self._vector_weight = vector_weight
        self._keyword_weight = keyword_weight
        self._candidate_multiplier = candidate_multiplier
        self._max_candidates = max_candidates

    def search(
        self,
        snapshot_id: EntityId,
        query: str,
        limit: int,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        """Retrieve ranked, filtered, deduplicated SearchHits within snapshot_id."""
        if limit < 1:
            raise InvalidInputError("Search limit must be >= 1.")
        if (
            filters is not None
            and filters.symbol_kind is not None
            and self._symbol_store is None
        ):
            raise InvalidInputError("filters.symbol_kind requires a configured SymbolStore.")

        clean_query = query.strip()
        if not clean_query:
            return []

        candidate_limit = min(self._max_candidates, max(limit * self._candidate_multiplier, 20))
        file_cache: dict[str, SourceFile | None] = {}
        symbol_cache: dict[str, Symbol | None] = {}

        def _filter_predicate(chunk: Chunk) -> bool:
            return self._matches_filters(
                snapshot_id,
                chunk,
                filters,
                file_cache=file_cache,
                symbol_cache=symbol_cache,
            )

        vector_hits: list[SearchHit] = []
        if (
            self._embedder is not None
            and self._vector_index is not None
            and self._vector_weight > 0.0
        ):
            vectors = self._embedder.embed([clean_query])
            if vectors and vectors[0]:
                raw_vec = self._vector_index.search(snapshot_id, vectors[0], candidate_limit)
                vector_hits = self._filter_and_dedup_branch(
                    snapshot_id, raw_vec, _filter_predicate
                )

        keyword_hits: list[SearchHit] = []
        if self._keyword_index is not None and self._keyword_weight > 0.0:
            raw_kw = self._keyword_index.search(snapshot_id, clean_query, candidate_limit)
            keyword_hits = self._filter_and_dedup_branch(snapshot_id, raw_kw, _filter_predicate)

        fused = self._fuse_rrf(vector_hits, keyword_hits)
        deduped = self._deduplicate_by_span_and_hash(fused)
        if not deduped:
            return []

        reranked = self._reranker.rerank(
            clean_query, deduped, limit=max(limit, len(deduped))
        )

        if self._graph_expander is not None:
            existing_ids = {hit.chunk.id for hit in reranked}
            expanded = self._graph_expander.expand(
                snapshot_id,
                reranked,
                existing_chunk_ids=existing_ids,
                filter_fn=_filter_predicate,
            )
            combined = self._deduplicate_by_span_and_hash([*reranked, *expanded])
        else:
            combined = reranked

        combined.sort(key=self._sort_key)
        return combined[:limit]

    @staticmethod
    def _sort_key(hit: SearchHit) -> tuple[float, str, int, int, str]:
        return (
            -round(hit.score, 12),
            hit.chunk.path,
            hit.chunk.start_line,
            hit.chunk.end_line,
            hit.chunk.id,
        )

    @staticmethod
    def _filter_and_dedup_branch(
        snapshot_id: EntityId,
        hits: Sequence[SearchHit],
        predicate: Callable[[Chunk], bool],
    ) -> list[SearchHit]:
        seen_ids: set[str] = set()
        kept: list[SearchHit] = []
        for hit in hits:
            if hit.chunk.snapshot_id != snapshot_id:
                continue
            if hit.chunk.id in seen_ids:
                continue
            if not predicate(hit.chunk):
                continue
            seen_ids.add(hit.chunk.id)
            kept.append(hit)
        return kept

    def _fuse_rrf(
        self,
        vector_hits: Sequence[SearchHit],
        keyword_hits: Sequence[SearchHit],
    ) -> list[SearchHit]:
        rrf_scores: dict[str, float] = {}
        chunks_by_id: dict[str, Chunk] = {}
        in_vector: set[str] = set()
        in_keyword: set[str] = set()

        for rank, hit in enumerate(vector_hits, start=1):
            cid = hit.chunk.id
            chunks_by_id[cid] = hit.chunk
            in_vector.add(cid)
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (
                self._vector_weight / (self._rrf_k + rank)
            )

        for rank, hit in enumerate(keyword_hits, start=1):
            cid = hit.chunk.id
            chunks_by_id[cid] = hit.chunk
            in_keyword.add(cid)
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (
                self._keyword_weight / (self._rrf_k + rank)
            )

        fused: list[SearchHit] = []
        for cid, score in rrf_scores.items():
            if cid in in_vector and cid in in_keyword:
                method = RetrievalMethod.HYBRID
            elif cid in in_vector:
                method = RetrievalMethod.VECTOR
            else:
                method = RetrievalMethod.KEYWORD
            fused.append(
                SearchHit(
                    chunk=chunks_by_id[cid],
                    score=score,
                    retrieval_method=method,
                )
            )

        fused.sort(key=self._sort_key)
        return fused

    @classmethod
    def _deduplicate_by_span_and_hash(cls, hits: Sequence[SearchHit]) -> list[SearchHit]:
        ordered = sorted(hits, key=cls._sort_key)
        seen_ids: set[str] = set()
        seen_spans: set[tuple[str, int, int]] = set()
        seen_hashes: set[tuple[str, str]] = set()
        unique: list[SearchHit] = []

        for hit in ordered:
            chunk = hit.chunk
            span_key = (chunk.file_id, chunk.start_line, chunk.end_line)
            hash_key = (chunk.file_id, chunk.content_hash)
            if chunk.id in seen_ids or span_key in seen_spans or hash_key in seen_hashes:
                continue
            seen_ids.add(chunk.id)
            seen_spans.add(span_key)
            seen_hashes.add(hash_key)
            unique.append(hit)

        return unique

    def _matches_filters(
        self,
        snapshot_id: EntityId,
        chunk: Chunk,
        filters: SearchFilters | None,
        *,
        file_cache: dict[str, SourceFile | None],
        symbol_cache: dict[str, Symbol | None],
    ) -> bool:
        if chunk.snapshot_id != snapshot_id:
            return False
        if filters is None:
            return True

        if filters.path_prefix is not None:
            prefix = filters.path_prefix.strip().lstrip("./")
            if prefix and not chunk.path.startswith(prefix):
                return False

        if filters.language is not None:
            expected_lang = filters.language.strip().lower()
            actual_lang = self._resolve_language(snapshot_id, chunk, file_cache)
            if actual_lang is None or actual_lang != expected_lang:
                return False

        if filters.symbol_kind is not None:
            if chunk.symbol_id is None or self._symbol_store is None:
                return False
            if chunk.symbol_id not in symbol_cache:
                symbol_cache[chunk.symbol_id] = self._symbol_store.get(
                    snapshot_id, chunk.symbol_id
                )
            sym = symbol_cache[chunk.symbol_id]
            if sym is None or sym.kind != filters.symbol_kind:
                return False

        return True

    def _resolve_language(
        self,
        snapshot_id: EntityId,
        chunk: Chunk,
        file_cache: dict[str, SourceFile | None],
    ) -> str | None:
        if self._file_store is not None:
            if chunk.file_id not in file_cache:
                file_cache[chunk.file_id] = self._file_store.get(snapshot_id, chunk.file_id)
            sf = file_cache[chunk.file_id]
            return sf.language.lower() if sf is not None else None

        suffix = PurePosixPath(chunk.path).suffix.lower()
        return _EXTENSION_TO_LANGUAGE.get(suffix)
