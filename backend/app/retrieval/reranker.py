"""Optional bounded reranker protocol and deterministic Phase 03 implementations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from app.contracts.models import SearchHit
from app.core.errors import InvalidInputError
from app.retrieval.tokenizer import tokenize_chunk_document, tokenize_code


@runtime_checkable
class Reranker(Protocol):
    """Optional post-fusion reranking stage bounded to top retrieved candidates."""

    def rerank(
        self, query: str, hits: Sequence[SearchHit], limit: int
    ) -> list[SearchHit]: ...


class NoOpReranker:
    """Default reranker preserving incoming fused rank order and scores."""

    def rerank(self, query: str, hits: Sequence[SearchHit], limit: int) -> list[SearchHit]:
        _ = query
        if limit < 1:
            raise InvalidInputError("Rerank limit must be >= 1.")
        return list(hits[:limit])


class LexicalOverlapReranker:
    """Deterministic bounded reranker boosting exact phrase and identifier overlap."""

    def __init__(
        self,
        *,
        max_candidates: int = 30,
        overlap_weight: float = 0.25,
        exact_phrase_boost: float = 0.35,
    ) -> None:
        if max_candidates < 1:
            raise InvalidInputError("max_candidates must be >= 1.")
        if overlap_weight < 0.0 or exact_phrase_boost < 0.0:
            raise InvalidInputError("Reranker weights must be >= 0.0.")

        self._max_candidates = max_candidates
        self._overlap_weight = overlap_weight
        self._exact_phrase_boost = exact_phrase_boost

    def rerank(self, query: str, hits: Sequence[SearchHit], limit: int) -> list[SearchHit]:
        if limit < 1:
            raise InvalidInputError("Rerank limit must be >= 1.")
        if not hits:
            return []

        clean_query = query.strip().lower()
        query_tokens = set(tokenize_code(clean_query, include_subtokens=True))
        bounded = list(hits[: self._max_candidates])

        reranked: list[SearchHit] = []
        for hit in bounded:
            doc_tokens = set(tokenize_chunk_document(hit.chunk, include_subtokens=True))
            overlap_ratio = (
                len(query_tokens & doc_tokens) / len(query_tokens) if query_tokens else 0.0
            )
            phrase_hit = bool(
                clean_query
                and (
                    clean_query in hit.chunk.text.lower()
                    or clean_query in hit.chunk.path.lower()
                )
            )
            boost = (overlap_ratio * self._overlap_weight) + (
                self._exact_phrase_boost if phrase_hit else 0.0
            )
            reranked.append(
                hit.model_copy(update={"score": hit.score + boost})
            )

        reranked.sort(
            key=lambda h: (
                -round(h.score, 12),
                h.chunk.path,
                h.chunk.start_line,
                h.chunk.end_line,
                h.chunk.id,
            )
        )
        return reranked[:limit]
