# `backend/app/core/errors.py`

## Purpose
Centralizes canonical API error codes, domain exception classes, secret redaction, and the `{error: {code, message, details}}` response envelope.

## Classes & Functions
- `ErrorCode(StrEnum)`: `invalid_input`, `not_found`, `snapshot_not_ready`, `conflict`, `validation_error`, `budget_exceeded`, `provider_unavailable`, `internal_error`.
- `redact_secrets(text: str, extra_secrets: Sequence[str] = ()) -> str`: Replaces explicit secret strings and regex-matched token prefixes (`gsk_`, `sk_`, `ghp_`, `github_pat_`), `Bearer` tokens, URL credentials, and `api_key`/`password`/`token` key-value pairs with `[REDACTED]`.
- `to_error_envelope(code, message, details=None, extra_secrets=()) -> dict[str, Any]`: Constructs the frozen error payload with recursive string sanitization.
- `AppError(Exception)` and subclasses:
  - `InvalidInputError` (400), `NotFoundError` (404), `SnapshotNotReadyError` (409), `BudgetExceededError` (429), `ProviderUnavailableError` (503).

## Design Rationale & Security
- Separating domain `AppError` exceptions from FastAPI allows services/adapters to raise typed errors without importing HTTP frameworks.
- Tested in `backend/tests/unit/test_config_and_errors.py`.

## Interview Questions & Answers
1. **Why sanitize error details recursively inside `to_error_envelope`?**
   Upstream library exceptions (e.g., database connection errors or HTTP client failures) frequently embed DSN passwords or Authorization headers; central scrubbing guarantees safe API responses.
