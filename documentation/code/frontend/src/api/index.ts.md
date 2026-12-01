# `frontend/src/api/index.ts`

## Purpose
Explicit client factory (`createApiClient(mode)`) and `VITE_USE_MOCK_API` initializer (`getInitialApiMode()`).

## Flow & Security Notes
- `getInitialApiMode()` returns `"http"` by default and only returns `"mock"` when `VITE_USE_MOCK_API === "true"`.
- Reads only public Vite build variables (`VITE_USE_MOCK_API`, `VITE_API_BASE_URL`); contains zero backend secrets or keys.
