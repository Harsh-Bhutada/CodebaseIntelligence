# `backend/app/retrieval/keyword_index.py`

## Purpose
Implements the frozen `KeywordIndex` protocol (`InMemoryBM25KeywordIndex`) using pure-Python Okapi BM25 with snapshot isolation and zero external dependencies.

## Mathematical Formula
For a corpus of $N$ chunks in a snapshot with average token length $\text{avgdl}$:
$$\text{IDF}(t) = \ln\left(1 + \frac{N - df(t) + 0.5}{df(t) + 0.5}\right)$$
$$\text{score}(D, Q) = \sum_{t \in \text{unique}(Q)} \text{IDF}(t) \cdot \frac{tf(t, D) \cdot (k_1 + 1)}{tf(t, D) + k_1 \cdot \left(1 - b + b \cdot \frac{|D|}{\text{avgdl}}\right)}$$
- Defaults: $k_1 = 1.5$, $b = 0.75$.
- Smoothed $\ln(1 + \dots)$ ensures IDF is strictly non-negative even on tiny 1–2 chunk test corpora.

## Complexity, Scalability & Alternatives
- **Indexing**: $O(\sum |D|)$ per snapshot; precomputes postings (`term -> {chunk_id: tf}`), `doc_lengths`, `avgdl`, and `idf_by_term` inside `index_chunks` so queries perform zero corpus-wide recomputation.
- **Query**: $O(|Q| + \sum_{t \in Q} df(t))$ postings scan + $O(M \log M)$ deterministic sort.
- **Alternatives**: `rank-bm25` (external dep, lacks native incremental snapshot partitions) or PostgreSQL `tsvector` GIN indexes (good future scale upgrade for >100k chunks in Phase 05+).
- **Limitation**: Stored in memory per process; re-indexed from authoritative SQL chunks on startup until persisted/cached.
- Tested in `backend/tests/unit/test_keyword_index.py`.

## Interview Questions & Answers
1. **Why use $\ln(1 + (N - df + 0.5)/(df + 0.5))$ instead of classic Robertson-Sparck Jones IDF?**
   Classic BM25 IDF turns negative whenever a term appears in more than half of the documents ($df > N/2$), which breaks small repository slices (2–3 chunks); adding `1` inside the logarithm keeps IDF non-negative while preserving rare-term emphasis.
2. **Why deduplicate query tokens before summing BM25?**
   Because `tokenize_code` emits both `verify_session_token` and `verify`, `session`, `token`, deduplicating query tokens avoids double-weighting repeated sub-tokens.
