# `frontend/src/api/client.ts`

## Purpose
Provides a typed `fetch`-based HTTP client for `/api/v1/health`, DTO-to-view-model mapping (`mapHealthResponse`), and standardized `ErrorEnvelopeDTO` parsing (`ApiClientError`).

## Functions & Classes
- `ApiClientError(status, code, message, details)`
- `mapHealthResponse(dto: HealthResponseDTO): HealthViewModel`
- `fetchHealth(baseUrl = "", fetchFn = fetch): Promise<HealthViewModel>`

## Security & Testing
- Frontend communicates solely with FastAPI `/api/v1`; never contacts Groq or PostgreSQL directly.
- Tested with mocked `fetch` in `frontend/tests/App.test.tsx`.
