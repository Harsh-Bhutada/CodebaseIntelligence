# `frontend/src/types/contracts.ts`

## Purpose
Exact TypeScript mirror of frozen snake_case DTO schemas in `backend/app/api/schemas.py` plus internal camelCase `HealthViewModel`.

## Phase 07 Addition
Added `SnapshotSummaryDTO` and `RepositoryDetailDTO` (extending `RepositorySummaryDTO` with `active_snapshot: SnapshotSummaryDTO | null`) to match `SnapshotSummaryResponse` and `RepositoryDetailResponse` in `backend/app/api/schemas.py` without altering any existing frozen types or Phase 00 exports.

## Frontend-to-Backend Data Flow
All API adapters (`HttpCodeIntelApiClient` and `MockCodeIntelApiClient`) speak exclusively in these frozen DTO contracts so switching from mock mode to Phase 08 FastAPI routes requires zero view-layer DTO rewrites.
