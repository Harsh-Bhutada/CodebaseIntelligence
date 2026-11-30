# `backend/app/core/logging.py`

## Purpose
Configures structured UTC JSON logging with an automatic secret-redaction filter.

## Classes & Functions
- `SecretRedactionFilter(logging.Filter)`: Intercepts `LogRecord`, formats the message, scrubs secrets via `redact_secrets`, and resets `record.args` when modified.
- `JsonLogFormatter(logging.Formatter)`: Outputs single-line JSON containing `timestamp` (UTC ISO 8601), `level`, `logger`, redacted `message`, optional `request_id`, and redacted `exception`.
- `configure_logging(level: str = "INFO", extra_secrets: Sequence[str] = ()) -> None`: Configures root logger handler cleanly.

## Design Rationale & Testing
- Clearing and replacing root handlers prevents duplicate log lines under Uvicorn reloads.
- Tested in `backend/tests/unit/test_config_and_errors.py`.

## Interview Questions & Answers
1. **Why clear `record.args` after redacting `record.getMessage()` in `SecretRedactionFilter`?**
   If `record.msg` contains `%s` placeholders and `record.args` still holds the unredacted secret tuple, downstream formatters would crash or re-inject unredacted values.
