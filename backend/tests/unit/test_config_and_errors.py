"""
Purpose:
    Verify Phase 00 core settings defaults, operational caps, error envelope mapping,
    secret redaction, and structured JSON logging.

Coverage:
    - Default Settings values (BAAI/bge-small-en-v1.5, dim 384, openai/gpt-oss-120b,
      allow_external_llm=False, empty groq_api_key, operational limits).
    - Comma-separated CORS_ORIGINS and ALLOWED_LOCAL_ROOTS parsing.
    - Invalid configuration boundary rejection (default_search_hits > max_search_hits).
    - AppError subclasses -> HTTP codes and {error: {code, message, details}} envelope.
    - Secret redaction in error messages, details, and JSON log records.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with Phase 00 dev dependencies.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_config_and_errors.py -v

Expected Results:
    All tests pass with exit code 0; zero secrets appear in error envelopes or logs.
"""

from __future__ import annotations

import json
import logging
from io import StringIO

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.errors import (
    BudgetExceededError,
    ErrorCode,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
    SnapshotNotReadyError,
    redact_secrets,
    to_error_envelope,
)
from app.core.logging import JsonLogFormatter, SecretRedactionFilter


def test_settings_defaults_match_approved_phase_00_decisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for env_key in (
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSION",
        "GROQ_MODEL",
        "GROQ_API_KEY",
        "ALLOW_EXTERNAL_LLM",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(env_key, raising=False)
    get_settings.cache_clear()

    settings = Settings(_env_file=None)
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert settings.embedding_dimension == 384
    assert settings.embedding_normalize is True
    assert settings.embedding_device == "cpu"
    assert settings.groq_model == "openai/gpt-oss-120b"
    assert settings.groq_api_key.get_secret_value() == ""
    assert settings.allow_external_llm is False
    assert settings.max_files == 2000
    assert settings.max_file_bytes == 524_288
    assert settings.max_total_bytes == 52_428_800
    assert settings.max_search_hits == 20
    assert settings.max_tool_rounds == 6
    assert settings.provider_timeout_seconds == 30


def test_settings_csv_parsing_and_safe_summary() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins="http://127.0.0.1:5173, http://localhost:5173",
        allowed_local_roots="C:/repos/one, C:/repos/two",
        groq_api_key="gsk_fake_test_token_12345678",
        database_url="postgresql+psycopg://user:supersecret@127.0.0.1:5432/db",
    )
    assert settings.cors_origins == ["http://127.0.0.1:5173", "http://localhost:5173"]
    assert settings.allowed_local_roots == ["C:/repos/one", "C:/repos/two"]
    summary = settings.safe_summary()
    serialized = json.dumps(summary)
    assert "gsk_fake_test_token_12345678" not in serialized
    assert "supersecret" not in serialized
    assert summary["groq_api_key_configured"] is True
    assert summary["database_configured"] is True


def test_settings_rejects_default_hits_exceeding_max_hits() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_search_hits=5, default_search_hits=10)


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code"),
    [
        (InvalidInputError("bad path"), 400, ErrorCode.INVALID_INPUT),
        (NotFoundError("missing repo"), 404, ErrorCode.NOT_FOUND),
        (SnapshotNotReadyError("staging"), 409, ErrorCode.SNAPSHOT_NOT_READY),
        (BudgetExceededError("too many files"), 429, ErrorCode.BUDGET_EXCEEDED),
        (ProviderUnavailableError("groq timeout"), 503, ErrorCode.PROVIDER_UNAVAILABLE),
    ],
)
def test_app_errors_map_to_frozen_status_and_envelope(
    exc: (
        InvalidInputError
        | NotFoundError
        | SnapshotNotReadyError
        | BudgetExceededError
        | ProviderUnavailableError
    ),
    expected_status: int,
    expected_code: ErrorCode,
) -> None:
    assert exc.status_code == expected_status
    envelope = exc.to_envelope()
    assert envelope["error"]["code"] == expected_code.value
    assert isinstance(envelope["error"]["details"], dict)


def test_secret_redaction_in_envelopes_and_json_logs() -> None:
    raw = (
        "Failed connecting postgresql+psycopg://admin:MyDbPass99@127.0.0.1:5432/app "
        "with key gsk_testsecretvalue12345 and Bearer abcdefghijklmno"
    )
    redacted = redact_secrets(raw, extra_secrets=["custom-secret-val"])
    assert "MyDbPass99" not in redacted
    assert "gsk_testsecretvalue12345" not in redacted
    assert "abcdefghijklmno" not in redacted

    envelope = to_error_envelope(
        ErrorCode.INTERNAL_ERROR,
        "Error with custom-secret-val",
        details={"dsn": "postgresql+psycopg://u:pw123@localhost/db"},
        extra_secrets=["custom-secret-val"],
    )
    dumped = json.dumps(envelope)
    assert "custom-secret-val" not in dumped
    assert "pw123" not in dumped

    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter(extra_secrets=["custom-secret-val"]))
    handler.addFilter(SecretRedactionFilter(extra_secrets=["custom-secret-val"]))
    test_logger = logging.getLogger("test.redaction")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False
    test_logger.info("Leak check custom-secret-val and gsk_anothersecret1234")

    log_line = json.loads(stream.getvalue().strip())
    assert "custom-secret-val" not in log_line["message"]
    assert "gsk_anothersecret1234" not in log_line["message"]
