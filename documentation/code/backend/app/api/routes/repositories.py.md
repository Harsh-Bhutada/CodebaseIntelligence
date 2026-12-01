# `backend/app/api/routes/repositories.py`

## Purpose
Thin synchronous FastAPI router implementing frozen repository endpoints:
- `POST /api/v1/repositories` -> `202 RepositoryJobAcceptedResponse`
- `GET /api/v1/repositories` -> `PaginatedResponse[RepositorySummaryResponse]`
- `GET /api/v1/repositories/{repo_id}` -> `RepositoryDetailResponse` (with `active_snapshot`)
- `POST /api/v1/repositories/{repo_id}/reindex` -> `202 RepositoryJobAcceptedResponse`
- `DELETE /api/v1/repositories/{repo_id}` -> `202 RepositoryJobAcceptedResponse`

## Execution Flow & Security
Synchronous handlers execute inside FastAPI's AnyIO worker pool, validate `EntityId` UUIDs and bounds via Pydantic/FastAPI, delegate lifecycle actions to `PostgresAnalysisService` (preserving conflict/queue/traversal/GitHub checks), and map domain models cleanly to frozen schemas.
