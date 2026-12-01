# `backend/app/contracts/protocols.py`

## Purpose
Freezes synchronous `typing.Protocol` interfaces for all pipeline components, intelligence services, and authoritative storage repositories.

## Protocols Defined
- **Ingestion/Parsing/Graph**: `RepositoryReader`, `Parser`, `Chunker`, `GraphBuilder`, `GraphQuery`.
- **Retrieval/Embeddings**: `Embedder` (exposes `model_name`, `model_revision`, `dimension`, `embed`), `VectorIndex`, `KeywordIndex`, `Retriever`.
- **LLM/Intelligence/Jobs**: `LLMProvider`, `Orchestrator`, `SummaryService`, `AnalysisService`.
- **Storage Repositories**: `RepositoryStore`, `SnapshotStore`, `JobStore` (documents detached job retention with `repo_id=None` / `snapshot_id=None` after repository deletion via `ON DELETE SET NULL`), `FileStore`, `SymbolStore`, `GraphStore`, `ChunkStore`, `SummaryStore`, `ReportStore`.

## Design Rationale & Alternatives
- All protocols are `@runtime_checkable` and **synchronous**, matching `ARCHITECTURE.md` and the Phase 00 sync boundary decision.
- **Alternative**: Abstract base classes (`abc.ABC`). Structural `Protocol` subtyping decouples tests and parallel phase fakes from inheritance hierarchies.
- **Limitations**: `@runtime_checkable` checks method presence, not argument/return types; static verification relies on `mypy --strict`.

## Integration & Testing
- Tested for runtime structural conformance in `backend/tests/unit/test_contracts.py`.

## Interview Questions & Answers
1. **Why freeze storage repository methods in Phase 00?**
   Phases 05, 06, and 07 execute in parallel; freezing exact store signatures prevents divergent data-access assumptions and minimizes integration rework in Phase 08.
2. **How does FastAPI stay responsive if protocols are synchronous?**
   FastAPI runs synchronous route handlers (`def`) in an AnyIO worker threadpool, while long-running ingestion/indexing jobs execute in bounded background workers.
