"""Standardized error codes, domain exceptions, error envelopes, and secret redaction."""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import StrEnum
from typing import Any

REDACTED_PLACEHOLDER = "[REDACTED]"

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Groq, OpenAI, and GitHub token prefixes
    re.compile(r"\b(?:gsk|sk|ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{12,}\b"),
    # Bearer authorization tokens
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{8,}"),
    # Passwords embedded in DB or HTTP URLs (scheme://user:password@host)
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://[^:/\s@]+:)([^@\s]+)(@)"),
    # Key=value or JSON-style key fields
    re.compile(
        r"(?i)((?:api_key|apikey|token|secret|password)\s*[=:]\s*)([^\s,;\"']+)",
        re.IGNORECASE,
    ),
)


class ErrorCode(StrEnum):
    """Canonical API and service error codes frozen in Phase 00."""

    INVALID_INPUT = "invalid_input"
    NOT_FOUND = "not_found"
    SNAPSHOT_NOT_READY = "snapshot_not_ready"
    CONFLICT = "conflict"
    VALIDATION_ERROR = "validation_error"
    BUDGET_EXCEEDED = "budget_exceeded"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    INTERNAL_ERROR = "internal_error"


def redact_secrets(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """Mask known token formats, URL credentials, and explicit secret values in text."""
    if not text:
        return text

    sanitized = text
    for secret in extra_secrets:
        if secret:
            sanitized = sanitized.replace(secret, REDACTED_PLACEHOLDER)

    for pattern in _SECRET_PATTERNS:
        if pattern.groups == 3:
            sanitized = pattern.sub(rf"\1{REDACTED_PLACEHOLDER}\3", sanitized)
        elif pattern.groups == 2:
            sanitized = pattern.sub(rf"\1{REDACTED_PLACEHOLDER}", sanitized)
        else:
            sanitized = pattern.sub(REDACTED_PLACEHOLDER, sanitized)
    return sanitized


def _sanitize_value(value: Any, extra_secrets: Sequence[str] = ()) -> Any:
    if isinstance(value, str):
        return redact_secrets(value, extra_secrets)
    if isinstance(value, dict):
        return {str(k): _sanitize_value(v, extra_secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_value(item, extra_secrets) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_value(item, extra_secrets) for item in value]
    return value


def to_error_envelope(
    code: ErrorCode | str,
    message: str,
    details: dict[str, Any] | None = None,
    extra_secrets: Sequence[str] = (),
) -> dict[str, Any]:
    """Build the standardized `{error: {code, message, details}}` response payload."""
    code_value = code.value if isinstance(code, ErrorCode) else str(code)
    clean_message = redact_secrets(message, extra_secrets)
    clean_details = _sanitize_value(details or {}, extra_secrets)
    return {
        "error": {
            "code": code_value,
            "message": clean_message,
            "details": clean_details,
        }
    }


class AppError(Exception):
    """Base application error carrying an explicit code, HTTP status, and safe details."""

    status_code: int = 500
    default_code: ErrorCode = ErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code or self.default_code
        if status_code is not None:
            self.status_code = status_code
        self.safe_message = redact_secrets(message)
        self.details: dict[str, Any] = _sanitize_value(details or {})
        super().__init__(self.safe_message)

    def to_envelope(self, extra_secrets: Sequence[str] = ()) -> dict[str, Any]:
        """Serialize the error into the frozen HTTP error envelope."""
        return to_error_envelope(self.code, self.safe_message, self.details, extra_secrets)


class InvalidInputError(AppError):
    """Raised when user input violates domain, path, or URL rules (HTTP 400)."""

    status_code = 400
    default_code = ErrorCode.INVALID_INPUT


class NotFoundError(AppError):
    """Raised when a requested entity or snapshot resource does not exist (HTTP 404)."""

    status_code = 404
    default_code = ErrorCode.NOT_FOUND


class SnapshotNotReadyError(AppError):
    """Raised when querying a snapshot whose status is not ready (HTTP 409)."""

    status_code = 409
    default_code = ErrorCode.SNAPSHOT_NOT_READY


class BudgetExceededError(AppError):
    """Raised when file, token, tool-round, or rate limits are exceeded (HTTP 429)."""

    status_code = 429
    default_code = ErrorCode.BUDGET_EXCEEDED


class ProviderUnavailableError(AppError):
    """Raised when an external LLM or required backing dependency is unavailable (HTTP 503)."""

    status_code = 503
    default_code = ErrorCode.PROVIDER_UNAVAILABLE
