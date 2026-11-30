# `backend/app/core/__init__.py`

## Purpose
Re-exports public core utilities (`Settings`, `get_settings`, `ErrorCode`, `AppError` subclasses, `redact_secrets`, `to_error_envelope`, `configure_logging`).

## Integration Relationships
Consumed by `app.main`, `app.api.health`, and future service/adapter layers.
