# `backend/app/main.py`

## Purpose
Application composition root (`create_app`) configuring FastAPI, structured logging, restricted CORS, standardized error envelope exception handlers, and `/api/v1` routing.

## Functions
- `_sanitize_validation_errors(errors: Any) -> list[dict[str, Any]]`: Strips raw input values from Pydantic `RequestValidationError` details so malformed requests carrying sensitive strings are not echoed back.
- `create_app(settings: Settings | None = None) -> FastAPI`: Configures logging, CORS (`cfg.cors_origins`, `allow_credentials=False`), handlers for `AppError`, `RequestValidationError` (422), `StarletteHTTPException`, and unexpected `Exception` (500), and mounts `health_router` under `/api/v1`.
- Module-level `app = create_app()` for Uvicorn ASGI startup.

## Security & Testing
- CORS is restricted to configured loopback frontend origins (`http://127.0.0.1:5173`, `http://localhost:5173`).
- All exception handlers scrub secret values using `cfg.secret_values()`.
- Tested in `backend/tests/integration/test_health_api.py`.

## Interview Questions & Answers
1. **Why sanitize `RequestValidationError` instead of returning FastAPI's default 422 payload?**
   FastAPI's default handler echoes the offending `input` field and uses `{detail: ...}` instead of the frozen `{error: {code, message, details}}` envelope.
