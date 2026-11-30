"""Structured JSON logging with secret redaction."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from app.core.errors import redact_secrets


class SecretRedactionFilter(logging.Filter):
    """Logging filter that scrubs sensitive values from log messages."""

    def __init__(self, extra_secrets: Sequence[str] = ()) -> None:
        super().__init__()
        self._extra_secrets = tuple(s for s in extra_secrets if s)

    def filter(self, record: logging.LogRecord) -> bool:
        rendered = record.getMessage()
        redacted = redact_secrets(rendered, self._extra_secrets)
        if redacted != rendered:
            record.msg = redacted
            record.args = ()
        return True


class JsonLogFormatter(logging.Formatter):
    """Single-line UTC JSON log formatter."""

    def __init__(self, extra_secrets: Sequence[str] = ()) -> None:
        super().__init__()
        self._extra_secrets = tuple(s for s in extra_secrets if s)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage(), self._extra_secrets),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = str(request_id)
        if record.exc_info:
            payload["exception"] = redact_secrets(
                self.formatException(record.exc_info), self._extra_secrets
            )
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(level: str = "INFO", extra_secrets: Sequence[str] = ()) -> None:
    """Configure root logger with structured JSON output and secret redaction."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level.upper())

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(JsonLogFormatter(extra_secrets=extra_secrets))
    handler.addFilter(SecretRedactionFilter(extra_secrets=extra_secrets))

    root_logger.handlers.clear()
    root_logger.addHandler(handler)
