# `backend/app/api/dependencies.py`

## Purpose
Centralized application composition root and FastAPI dependency providers binding PostgreSQL storage, Chroma derived vector storage, shared `InMemoryBM25KeywordIndex`, local embedder, consent-gated `GroqLLMProvider`, `PostgresAnalysisService`, `SnapshotAwareRetriever`, `ToolCallingOrchestrator`, and `HierarchicalSummaryService`.

## Classes & Functions
- `AppContainer`: Holds singletons created once per FastAPI lifespan (never mutable request-scoped DB sessions).
- `_verify_database_schema_ready`: Confirms `SELECT 1` and presence of Alembic tables without running migrations automatically during startup.
- `build_container`: Validates dependencies cleanly, shares a single `SnapshotAwareRetriever` (backed by one `InMemoryBM25KeywordIndex`) across ingestion, `/search`, and `/chat`, and cleans up partial engines/workers/clients on initialization failure.
- `shutdown_container`: Drains bounded `PostgresAnalysisService` threads (`shutdown(wait=True)`) **before** disposing SQLAlchemy engine (`owns_engine=True`) or closing clients.
- `get_container` / `get_storage` / `get_analysis_service` / `get_retriever` / `get_orchestrator` / `get_summary_service`: Thin FastAPI dependency providers raising sanitized `503 ProviderUnavailableError` when storage initialization failed or DB is unconfigured.
- `make_database_probe`, `make_vector_store_probe`, `make_llm_provider_probe`: Non-mutating health readiness probes distinguishing `not_configured`, `unavailable`, and `ready`.

## Interview Q&A
- **Q:** Why must `SnapshotAwareRetriever` be shared between `PostgresAnalysisService`, `/search`, and `ToolCallingOrchestrator`?
  **A:** Creating separate `InMemoryBM25KeywordIndex` instances would fracture in-memory keyword indexes; sharing `analysis_service.retriever` ensures ingestion hydration, eviction, and lazy PostgreSQL reconstruction stay coherent.
