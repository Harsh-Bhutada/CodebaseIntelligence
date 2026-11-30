# `backend/app/retrieval/vector_index.py`

## Purpose
Implements the frozen `VectorIndex` protocol backed by Chroma (`PersistentClient` or `EphemeralClient`), enforcing strict `snapshot_id` isolation and embedding config compatibility.

## Classes & Methods
- `ChromaVectorIndex`:
  - `upsert(chunks, vectors, embedding_config)`: Validates equal lengths, single-snapshot batching, vector dimensions, and matching `EmbeddingConfigMetadata`; stores `snapshot_id`, `file_id`, `path`, `start_line`, `end_line`, `symbol_id`, `content_hash`, and embedding metadata.
  - `search(snapshot_id, vector, limit)`: Validates `limit >= 1` and dimension match, queries strictly with `where={"snapshot_id": snapshot_id}`, handles empty collections/snapshots safely, converts cosine distance to `1.0 - distance`, and sorts deterministically by `(-score, path, start_line, id)`.
  - `delete_snapshot(snapshot_id)`: Removes all vectors matching `snapshot_id`.

## Design Rationale & Testing
- Collection metadata tracks `embedding_model`, `embedding_model_revision`, `embedding_dimension`, and `embedding_normalize`; incompatible updates raise `InvalidInputError` so model changes require full reindexing.
- Tested in `backend/tests/unit/test_vector_retrieval.py`.

## Interview Questions & Answers
1. **How does `ChromaVectorIndex` guarantee zero cross-snapshot leakage?**
   Every `upsert`, `search`, and `delete_snapshot` filters strictly by `where={"snapshot_id": snapshot_id}` and checks snapshot presence before calling Chroma's `query()`.
