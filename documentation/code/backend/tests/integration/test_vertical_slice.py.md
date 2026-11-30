# `backend/tests/integration/test_vertical_slice.py`

## Purpose
Offline end-to-end integration test exercising `VerticalSliceService` over `sample_python_repo` with `LocalRepositoryReader`, `BaselineLineChunker`, `ChromaVectorIndex` (`EphemeralClient`), `InMemoryStorageBundle`, and deterministic fake `Embedder`/`LLMProvider`.
