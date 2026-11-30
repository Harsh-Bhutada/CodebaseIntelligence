# `frontend/tsconfig.json`, `tsconfig.app.json`, and `tsconfig.node.json`

## Purpose
Configures strict TypeScript project references (`strict: true`, `noImplicitAny: true`, `noUnusedLocals: true`, `noUnusedParameters: true`, `noUncheckedIndexedAccess: true`) for `src/`, `tests/`, and `vite.config.ts`.

## Design Rationale
- Eliminates implicit `any` and enforces safe indexed access at compile time across API contract DTOs and React components.
