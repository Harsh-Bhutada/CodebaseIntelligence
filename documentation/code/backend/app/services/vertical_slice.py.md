# `backend/app/services/vertical_slice.py`

## Purpose
Composes the Phase 01 local ingestion-to-RAG workflow (`VerticalSliceService`) over `LocalRepositoryReader`, `BaselineLineChunker`, `Embedder`, `ChromaVectorIndex`, `InMemoryStorageBundle`, and `BaselineRAGOrchestrator`.

## Methods
- `ingest_local(location, name=None, allow_external_llm=False) -> tuple[Repository, Snapshot]`: Reads files, creates a `STAGING` snapshot, chunks and embeds text, upserts to Chroma, marks snapshot `READY`, and updates `active_snapshot_id`.
- `ask(snapshot_id, question) -> Answer`: Delegates to `BaselineRAGOrchestrator.answer`.

## Testing
- Verified end-to-end offline in `backend/tests/integration/test_vertical_slice.py`.
