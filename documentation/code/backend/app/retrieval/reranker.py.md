# `backend/app/retrieval/reranker.py`

## Purpose
Defines the optional bounded `Reranker` protocol along with `NoOpReranker` (default) and `LexicalOverlapReranker` (deterministic offline overlap + exact-phrase booster).

## Classes
- `Reranker(Protocol)`: `rerank(query: str, hits: Sequence[SearchHit], limit: int) -> list[SearchHit]`.
- `NoOpReranker`: Preserves incoming rank order and scores up to `limit`.
- `LexicalOverlapReranker(max_candidates=30, overlap_weight=0.25, exact_phrase_boost=0.35)`: Bounded to `max_candidates` hits; adds query-token overlap ratio and verbatim substring boost, sorting deterministically.

## Design Rationale & Testing
- Keeping reranking behind a protocol allows plugging in a cross-encoder later without changing `HybridRetriever`, while Phase 03 stays 100% offline with zero model downloads.
- Tested in `backend/tests/unit/test_hybrid_retrieval.py`.

## Interview Questions & Answers
1. **Why bound reranking to `max_candidates` (default 30)?**
   Rerankers inspect full chunk text per candidate; bounding candidate count keeps query latency predictable regardless of repository size.
