# `frontend/src/api/client.ts`

## Purpose
Defines the shared `CodeIntelApiClient` interface and real HTTP adapter `HttpCodeIntelApiClient` covering all 15 frozen `/api/v1` endpoints, while preserving Phase 00 exports `ApiClientError`, `mapHealthResponse`, and `fetchHealth`.

## Architecture & Request Lifecycle
- **Interfaces:** `CodeIntelApiClient`, `PaginationParams`, `SymbolQueryParams`, `FileSpanParams`, `GraphQueryParams`, `HttpClientOptions`.
- **Timeout & Cancellation:** `createTimeoutController` combines caller `AbortSignal` with a bounded request timeout (`DEFAULT_REQUEST_TIMEOUT_MS = 30_000` for fast endpoints and `DEFAULT_CHAT_TIMEOUT_MS = 180_000` for `/chat` multi-round LLM calls) so unmounted components, mode switches, or rapid search queries cancel stale requests cleanly.
- **No Silent Mock Fallback or Retries:** HTTP errors (`4xx`/`5xx`), timeouts, or malformed payloads throw `ApiClientError` (`status`, `code`, `details`) without retrying mutations or activating mock mode.
- **Runtime Shape Validation:** `requestJson` verifies non-null object/array structure before returning typed DTOs (`invalid_response` error on unexpected shapes).

## Security & Complexity
URL path segments use `encodeURIComponent`; `ErrorEnvelopeDTO` error details avoid secret leakage. Per-request parsing overhead is `O(payload_size)`.

## Interview Q&A
- **Q:** Why use an explicit `CodeIntelApiClient` interface instead of checking `if (MOCK)` inside each feature?
  **A:** Dependency inversion keeps UI components agnostic of data transport, guarantees mock and live HTTP paths satisfy the identical TypeScript contract, and makes mock removal trivial before production deployment.
