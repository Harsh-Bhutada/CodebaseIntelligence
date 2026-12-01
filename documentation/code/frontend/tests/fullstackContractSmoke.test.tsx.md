# `frontend/tests/fullstackContractSmoke.test.tsx`

## Purpose
Verifies Phase 09 default Live HTTP mode, absence of silent mock fallback on 503 errors, `ReportPanel` <-> `OverviewPanel` status synchronization, Q&A citation source highlighting, and race-free repository switching during background `delete` (`repo_id: null`). Note: mocked `fetch` tests HTTP wire contracts deterministically; live Uvicorn + Vite browser verification is tracked separately.

## Execution & Status
- Run from `frontend/`: `npx vitest run tests/fullstackContractSmoke.test.tsx`
- **Current status:** `PASSED` (passed as part of full `npx vitest run` suite on `2026-12-02`).
