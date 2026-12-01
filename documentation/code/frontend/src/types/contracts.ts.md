# `frontend/src/types/contracts.ts`

## Purpose
Defines strict TypeScript wire DTO interfaces (`*DTO`) synchronized with `backend/app/api/schemas.py` (`snake_case`) and internal `camelCase` view models (`HealthViewModel`).

## Design Rationale
- Separating wire `*DTO` types from internal `camelCase` UI view models preserves the cross-language naming boundary defined in `ARCHITECTURE.md`.
- `JobStatusDTO.repo_id` is `EntityId | null` (approved Decision 3 delta) so frontend polling can read terminal `succeeded` state on a `delete` job after repository removal, while `RepositoryJobAcceptedResponseDTO.repo_id` remains `EntityId`.
