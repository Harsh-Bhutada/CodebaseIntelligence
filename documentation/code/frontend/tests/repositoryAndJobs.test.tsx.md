# `frontend/tests/repositoryAndJobs.test.tsx`

## Purpose
Component and hook tests covering `RepositoryModal` validation/source-aware external LLM consent (`false` default for local directories, `true` default for public GitHub URLs)/duplicate-submit guard, `useJobPoller` sequential polling/unmount cleanup/interrupted-poll recovery via `Resume status check`, delete confirmation UI, and `App` mode switch state reset (`mock` -> `http`).

## Execution & Status
- Run from `frontend/`: `npm test -- --run tests/repositoryAndJobs.test.tsx`
- **Current status:** `PASSED` (4 tests passed as part of `18 passed` across 5 files on `2026-12-01`).
