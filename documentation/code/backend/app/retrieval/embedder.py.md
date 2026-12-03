# `backend/app/retrieval/embedder.py`

## Purpose
Implements the frozen `Embedder` protocol targeting local CPU inference with `sentence-transformers` (`BAAI/bge-small-en-v1.5`, 384 dimensions).

## Classes & Functions
- `LocalSentenceTransformerEmbedder`:
  - Initializes the underlying model (via `SentenceTransformer` or injected `model_loader` in tests).
  - Validates `actual_dim == expected_dimension` at initialization (`InvalidInputError` on mismatch).
  - Exposes `model_name`, `model_revision`, `dimension`, `normalize`, `max_input_tokens`, `count_tokens(text)`, and `metadata() -> EmbeddingConfigMetadata`.
  - `_validate_token_lengths(texts)`: Checks `count_tokens(text)` against `max_input_tokens` (`min(max_seq_length, self._max_input_tokens)`) with `truncation=False` and raises `InvalidInputError` instead of silently truncating.
  - `embed(texts: list[str]) -> list[list[float]]`: Encodes texts consistently with `normalize_embeddings=self._normalize`.

## Design Rationale & Testing
- Dependency-injected `model_loader` lets offline unit tests verify dimension validation, token-limit guards, and normalization without downloading HuggingFace weights.
- Tested in `backend/tests/unit/test_vector_retrieval.py`.

## Interview Questions & Answers
1. **Why validate `get_sentence_embedding_dimension()` at initialization?**
   Catching a dimension mismatch between `EMBEDDING_MODEL` and `EMBEDDING_DIMENSION` at startup prevents corrupted or incompatible vector index writes.
