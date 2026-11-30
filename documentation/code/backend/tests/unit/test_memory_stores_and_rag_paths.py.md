# `backend/tests/unit/test_memory_stores_and_rag_paths.py`

## Purpose
Unit tests verifying `InMemorySymbolStore`, `InMemoryGraphStore`, strict snapshot isolation, defensive copy semantics, and both retrieval paths (`retriever=None` vs injected `Retriever`, plus failure propagation) on `BaselineRAGOrchestrator`.
