# `backend/app/api/schemas.py`

## Purpose
Freezes all HTTP JSON (`snake_case`) request/response DTOs, pagination bounds, error envelopes, and OpenAPI schema examples for `/api/v1`.

## Key DTOs & Constants
- Constants: `API_V1_PREFIX = "/api/v1"`, `DEFAULT_PAGE_LIMIT = 50`, `MAX_PAGE_LIMIT = 200`, `DEFAULT_SEARCH_LIMIT = 10`, `MAX_SEARCH_LIMIT = 20`, `MAX_CHAT_HISTORY_LENGTH = 20`.
- Health/Error: `DependencyState` (`ready`, `unavailable`, `not_configured`), `HealthDependencies`, `HealthResponse`, `ErrorDetail`, `ErrorEnvelope`.
- Pagination: `PaginatedResponse[T]`.
- Endpoints DTOs: `CreateRepositoryRequest`, `RepositoryJobAcceptedResponse` (`repo_id` non-nullable at `202` submission), `RepositorySummaryResponse`, `SnapshotSummaryResponse`, `RepositoryDetailResponse`, `JobStatusResponse` (`repo_id` nullable `EntityId | None` so completed deletion jobs remain pollable), `FileSummaryResponse`, `FileContentResponse`, `SymbolResponse`, `GraphNodeResponse`, `GraphEdgeResponse`, `UnresolvedReferenceResponse`, `GraphResponse`, `SearchRequest`, `ChunkResponse`, `SearchHitResponse`, `SearchResponse`, `ChatMessageDTO`, `ChatRequest`, `CitationResponse`, `ChatResponse`, `ReportResponse`.

## Design Rationale & Testing
- All DTOs inherit `ApiSchemaModel` (`extra="forbid"`) so undocumented fields fail loudly with HTTP 422.
- Tested in `backend/tests/unit/test_contracts.py` and `backend/tests/integration/test_health_api.py`.

## Interview Questions & Answers
1. **Why enforce `extra="forbid"` on API request/response DTOs?**
   Rejecting unexpected input keys prevents silent typos in client payloads and ensures OpenAPI contracts stay strictly synchronized with `frontend/src/types/contracts.ts`.
