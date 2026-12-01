# `frontend/tests/apiClientAndMock.test.ts`

## Purpose
Unit tests for `HttpCodeIntelApiClient` URL/query/body construction, `ApiClientError` envelope parsing, malformed payload rejection, `AbortSignal` cancellation, explicit `VITE_USE_MOCK_API` selection, and `MockCodeIntelApiClient` failure + detached delete job (`repo_id: null`).

## Execution & Status
- Run from `frontend/`: `npm test -- --run tests/apiClientAndMock.test.ts`
- **Current status:** `PASSED` (4 tests passed as part of `18 passed` across 5 files on `2026-12-01`).
