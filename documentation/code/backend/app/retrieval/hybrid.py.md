# `backend/app/retrieval/hybrid.py`

## Purpose
Implements the frozen `Retriever` protocol (`HybridRetriever`), combining semantic vector search, BM25 keyword search via Reciprocal Rank Fusion (RRF), metadata filtering (`SearchFilters`), deduplication, optional bounded reranking, and optional graph expansion.

## Ranking & Filtering Pipeline
1. **Validation**: Validates `limit >= 1` and ensures `SymbolStore` is provided whenever `filters.symbol_kind` is set (`InvalidInputError` otherwise).
2. **Candidate Retrieval**: Queries configured `VectorIndex` and `KeywordIndex` up to `candidate_limit = min(max_candidates, max(limit * candidate_multiplier, 20))` (`candidate_multiplier=3`).
3. **Early Snapshot & Filter Enforcement**: Drops cross-snapshot chunks and applies `path_prefix`, `language` (`FileStore` authoritative lookup, or recognized-extension fallback when `FileStore` is `None`), and `symbol_kind` (`SymbolStore`). Unknown metadata never satisfies a filter.
4. **RRF Fusion**:
   $$\text{RRF}(d) = \sum_{b \in \{\text{vector}, \text{keyword}\}} \frac{w_b}{k_{\text{rrf}} + \text{rank}_b(d)}$$
   (`rrf_k=60`, `vector_weight=1.0`, `keyword_weight=1.0`; absent branches contribute `0`). Tags `HYBRID` if present in both branches.
5. **Deduplication & Deterministic Ties**: Deduplicates by `chunk.id`, `(file_id, start_line, end_line)`, and `(file_id, content_hash)`; sorts by `(-round(score, 12), path, start_line, end_line, id)`.
6. **Reranking & Graph Expansion**: Applies `Reranker`, expands via `GraphContextExpander` (re-applying `_matches_filters`), deduplicates, sorts, and returns `[:limit]`.

## Limitations
- Candidate-pool truncation (`max_candidates=100`) before post-filtering means a highly selective filter matching <1% of chunks may yield fewer than `limit` results until SQL-backed pre-filtering is added in Phase 05+.
- RRF scores are ordinal fusion scores, not calibrated probabilities.
- Tested in `backend/tests/unit/test_hybrid_retrieval.py`.

## Interview Questions & Answers
1. **Why use Reciprocal Rank Fusion instead of normalizing and adding raw cosine and BM25 scores?**
   Cosine similarity lies in `[-1, 1]` while BM25 is unbounded positive (`[0, \infty)`); raw score normalization is sensitive to outliers and corpus size, whereas RRF depends strictly on rank position and is robust across heterogeneous retrievers.
2. **Why require `SymbolStore` explicitly when `filters.symbol_kind` is provided?**
   Because frozen `Chunk` objects store `symbol_id` rather than `symbol_kind`; silently ignoring the filter would return misleading un-filtered results.
