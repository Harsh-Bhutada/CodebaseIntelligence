"""In-process snapshot-isolated Okapi BM25 index implementing KeywordIndex."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence

from app.contracts.models import Chunk, EntityId, RetrievalMethod, SearchHit
from app.core.errors import InvalidInputError
from app.retrieval.tokenizer import tokenize_chunk_document, tokenize_code


class _SnapshotBM25State:
    """Precomputed BM25 statistics and inverted index for a single snapshot."""

    def __init__(
        self,
        chunks: dict[EntityId, Chunk],
        *,
        include_subtokens: bool,
        include_path: bool,
    ) -> None:
        self.chunks_by_id: dict[EntityId, Chunk] = dict(chunks)
        self.doc_lengths: dict[EntityId, int] = {}
        self.postings: dict[str, dict[EntityId, int]] = defaultdict(dict)
        doc_freq: Counter[str] = Counter()

        total_length = 0
        for chunk_id, chunk in self.chunks_by_id.items():
            tokens = tokenize_chunk_document(
                chunk,
                include_subtokens=include_subtokens,
                include_path=include_path,
            )
            doc_len = len(tokens)
            self.doc_lengths[chunk_id] = doc_len
            total_length += doc_len

            if doc_len == 0:
                continue

            term_counts = Counter(tokens)
            for term, tf in term_counts.items():
                self.postings[term][chunk_id] = tf
                doc_freq[term] += 1

        num_docs = len(self.chunks_by_id)
        self.num_docs = num_docs
        self.avgdl = (total_length / num_docs) if num_docs > 0 else 0.0

        # Non-negative smoothed IDF: ln(1 + (N - df + 0.5) / (df + 0.5))
        self.idf_by_term: dict[str, float] = {
            term: math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            for term, df in doc_freq.items()
        }


class InMemoryBM25KeywordIndex:
    """Pure-Python Okapi BM25 keyword index enforcing strict snapshot isolation."""

    def __init__(
        self,
        *,
        k1: float = 1.5,
        b: float = 0.75,
        include_subtokens: bool = True,
        include_path: bool = True,
    ) -> None:
        if k1 < 0.0:
            raise InvalidInputError("BM25 k1 must be >= 0.0.")
        if b < 0.0 or b > 1.0:
            raise InvalidInputError("BM25 b must be within [0.0, 1.0].")

        self._k1 = k1
        self._b = b
        self._include_subtokens = include_subtokens
        self._include_path = include_path
        self._snapshots: dict[EntityId, _SnapshotBM25State] = {}

    @property
    def k1(self) -> float:
        return self._k1

    @property
    def b(self) -> float:
        return self._b

    def index_chunks(self, snapshot_id: EntityId, chunks: Sequence[Chunk]) -> None:
        """Index chunks for snapshot_id and precompute TF, DF, IDF, and avgdl."""
        for chunk in chunks:
            if chunk.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "All chunks passed to index_chunks must belong to snapshot_id.",
                    details={"expected": snapshot_id, "actual": chunk.snapshot_id},
                )

        existing = self._snapshots.get(snapshot_id)
        merged: dict[EntityId, Chunk] = dict(existing.chunks_by_id) if existing else {}
        for chunk in chunks:
            merged[chunk.id] = chunk

        self._snapshots[snapshot_id] = _SnapshotBM25State(
            merged,
            include_subtokens=self._include_subtokens,
            include_path=self._include_path,
        )

    def search(self, snapshot_id: EntityId, query: str, limit: int) -> list[SearchHit]:
        """Score and rank matching chunks in snapshot_id using Okapi BM25."""
        if limit < 1:
            raise InvalidInputError("Search limit must be >= 1.")

        state = self._snapshots.get(snapshot_id)
        if state is None or state.num_docs == 0 or state.avgdl == 0.0:
            return []

        raw_query_tokens = tokenize_code(query, include_subtokens=self._include_subtokens)
        if not raw_query_tokens:
            return []

        # Deduplicate query terms so sub-token decomposition does not double-weight terms.
        query_terms = list(dict.fromkeys(raw_query_tokens))
        scores: dict[EntityId, float] = defaultdict(float)

        for term in query_terms:
            idf = state.idf_by_term.get(term)
            if idf is None or idf <= 0.0:
                continue
            term_postings = state.postings.get(term)
            if not term_postings:
                continue

            for chunk_id, tf in term_postings.items():
                dl = state.doc_lengths[chunk_id]
                norm_factor = 1.0 - self._b + self._b * (dl / state.avgdl)
                denom = tf + self._k1 * norm_factor
                if denom <= 0.0:
                    continue
                term_score = idf * ((tf * (self._k1 + 1.0)) / denom)
                if term_score > 0.0:
                    scores[chunk_id] += term_score

        hits = [
            SearchHit(
                chunk=state.chunks_by_id[chunk_id],
                score=score,
                retrieval_method=RetrievalMethod.KEYWORD,
            )
            for chunk_id, score in scores.items()
            if score > 0.0
        ]

        hits.sort(
            key=lambda h: (
                -round(h.score, 12),
                h.chunk.path,
                h.chunk.start_line,
                h.chunk.end_line,
                h.chunk.id,
            )
        )
        return hits[:limit]

    def delete_snapshot(self, snapshot_id: EntityId) -> None:
        """Remove all indexed keyword data for snapshot_id."""
        self._snapshots.pop(snapshot_id, None)
