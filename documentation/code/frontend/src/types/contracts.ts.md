# `frontend/src/types/contracts.ts`

## Purpose
Defines strict TypeScript wire DTO interfaces (`*DTO`) synchronized with `backend/app/api/schemas.py` (`snake_case`) and internal `camelCase` view models (`HealthViewModel`).

## Design Rationale
- Separating wire `*DTO` types from internal `camelCase` UI view models preserves the cross-language naming boundary defined in `ARCHITECTURE.md`.
