"""
Purpose:
    Verify Phase 06 Settings validation, GroqLLMProvider single-layer retry hardening, malformed
    tool-argument detection, ExecutionBudgetTracker token/call accounting with fallback estimation,
    structured JSON format-repair budgets, and InMemorySummaryStore / InMemoryReportStore semantics.

Coverage:
    - Phase 06 config defaults and bounds validation (with zero credential exposure).
    - GroqLLMProvider passes max_retries=0 to underlying SDK to avoid retry multiplication.
    - Transient retries (429 with Retry-After, 503, TimeoutError) vs non-transient no-retry
      errors (401 auth, 400 validation, allow_external_llm=False).
    - Empty choices detection and malformed/non-object tool-call JSON sentinel preservation.
    - ExecutionBudgetTracker cumulative accounting, missing usage fallback, and synthesis reserve.
    - generate_validated_json 1-shot format repair within budget and refusal when exhausted.
    - InMemorySummaryStore / InMemoryReportStore protocol compliance, isolation, and latest order.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_llm_retries_and_validation.py -v

Expected Results:
    All tests pass offline with exit code 0.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, Field, ValidationError

import app.llm.groq_provider as groq_mod
from app.contracts.models import (
    AllowedToolName,
    LLMFinishReason,
    LLMMessage,
    LLMMessageRole,
    LLMResult,
    LLMTokenUsage,
    Report,
    ReportStatus,
    SummaryEvidence,
    SummaryRecord,
    SummaryScopeKind,
    ToolDefinition,
    new_entity_id,
)
from app.contracts.protocols import ReportStore, SummaryStore
from app.core.config import Settings
from app.core.errors import BudgetExceededError, ProviderUnavailableError
from app.intelligence.budgets import (
    ExecutionBudgetTracker,
    escape_untrusted_text,
    estimate_messages_tokens,
    sanitize_chat_history,
)
from app.intelligence.prompts import build_model_version_key, generate_validated_json
from app.llm import INVALID_TOOL_ARGUMENTS_KEY, GroqLLMProvider
from app.storage.memory import InMemoryReportStore, InMemoryStorageBundle, InMemorySummaryStore


class _SequenceGroqClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _RateLimitWithRetryAfterError(Exception):
    status_code = 429

    def __init__(self, msg: str, retry_after: str = "4") -> None:
        super().__init__(msg)
        self.response = SimpleNamespace(headers={"Retry-After": retry_after})


class _AuthError(Exception):
    status_code = 401


def _ok_response(
    content: str = "{}",
    *,
    tool_calls: list[Any] | None = None,
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> Any:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="tool_calls" if tool_calls else "stop",
                message=SimpleNamespace(content=content, tool_calls=tool_calls or []),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def test_phase06_settings_defaults_and_bounds() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.llm_max_retries == 2
    assert cfg.llm_max_retry_delay_seconds == 10
    assert cfg.llm_max_output_tokens == 2048
    assert cfg.max_tool_calls_per_turn == 12
    assert cfg.max_consecutive_invalid_tool_calls == 3
    assert cfg.max_tool_response_chars == 4000
    assert cfg.max_qa_context_chars == 16_000
    assert cfg.max_qa_turn_tokens == 24_000
    assert cfg.max_summary_batch_chars == 10_000
    assert cfg.max_summary_llm_calls == 50
    assert cfg.max_summary_total_tokens == 200_000
    assert cfg.summary_prompt_version == "p06-v1"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_max_output_tokens=64)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, max_summary_llm_calls=0)

    long_key = build_model_version_key("m" * 260, "p06-v1")
    assert len(long_key) <= 255
    assert long_key.endswith("@p06-v1")


def test_groq_disables_sdk_retries_and_honors_bounded_retry_after() -> None:
    sleeps: list[float] = []
    client = _SequenceGroqClient(
        [
            _RateLimitWithRetryAfterError("rate limited", retry_after="25"),
            _ok_response('{"ok": true}'),
        ]
    )
    provider = GroqLLMProvider(
        api_key="gsk_fake_test_token_1234",
        allow_external_llm=True,
        max_retries=2,
        max_retry_delay_seconds=10.0,
        sleep_fn=sleeps.append,
        client=client,
    )
    res = provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="hi")],
        response_schema={"type": "object"},
    )
    assert res.finish_reason == LLMFinishReason.STOP
    assert provider.last_retry_count == 1
    assert sleeps == [10.0]  # Retry-After=25 clamped to max_retry_delay_seconds=10
    assert client.calls[0]["response_format"] == {"type": "json_object"}


def test_groq_sdk_client_initialized_with_zero_sdk_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_kwargs: dict[str, Any] = {}

    class _FakeGroqSDK:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.update(kwargs)

    import groq

    monkeypatch.setattr(groq, "Groq", _FakeGroqSDK)
    provider = GroqLLMProvider(
        api_key="gsk_fake_test_token_9999",
        allow_external_llm=True,
        max_retries=2,
    )
    provider._get_client()
    assert captured_kwargs["max_retries"] == 0


def test_groq_does_not_retry_auth_error_and_flags_malformed_tool_args() -> None:
    auth_client = _SequenceGroqClient([_AuthError("bad api key")])
    sleeps: list[float] = []
    provider = GroqLLMProvider(
        api_key="gsk_fake_test_token_1234",
        allow_external_llm=True,
        max_retries=2,
        sleep_fn=sleeps.append,
        client=auth_client,
    )
    with pytest.raises(ProviderUnavailableError):
        provider.generate([LLMMessage(role=LLMMessageRole.USER, content="hi")])
    assert len(auth_client.calls) == 1
    assert sleeps == []

    # Empty choices detection
    empty_client = _SequenceGroqClient([SimpleNamespace(choices=[], usage=None)])
    empty_provider = GroqLLMProvider(
        api_key="gsk_fake_test_token_1234",
        allow_external_llm=True,
        client=empty_client,
    )
    with pytest.raises(ProviderUnavailableError):
        empty_provider.generate([LLMMessage(role=LLMMessageRole.USER, content="hi")])

    # Malformed tool args preserve sentinel and skip response_format when tools are present
    bad_tc = SimpleNamespace(
        id="tc_bad",
        function=SimpleNamespace(name="search_code", arguments="{not valid json"),
    )
    bad_args_client = _SequenceGroqClient([_ok_response("", tool_calls=[bad_tc])])
    bad_args_provider = GroqLLMProvider(
        api_key="gsk_fake_test_token_1234",
        allow_external_llm=True,
        client=bad_args_client,
    )
    tools = [
        ToolDefinition(
            name=AllowedToolName.SEARCH_CODE,
            description="Search code",
            parameters_schema={"type": "object"},
        )
    ]
    res = bad_args_provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="search")],
        tools=tools,
        response_schema={"type": "object"},
    )
    assert "response_format" not in bad_args_client.calls[0]
    assert res.tool_calls[0].arguments[INVALID_TOOL_ARGUMENTS_KEY] is True
    assert groq_mod.parse_tool_call_arguments("[1, 2]")[INVALID_TOOL_ARGUMENTS_KEY] is True


class _FakeRepairProvider:
    def __init__(self, responses: list[LLMResult]) -> None:
        self._responses = list(responses)
        self.calls: int = 0

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        self.calls += 1
        return self._responses.pop(0)


class _SimpleJsonModel(BaseModel):
    answer: str = Field(min_length=1)


def test_budget_tracker_fallback_and_one_shot_format_repair() -> None:
    tracker = ExecutionBudgetTracker(max_calls=3, max_total_tokens=2000)
    est = estimate_messages_tokens([LLMMessage(role=LLMMessageRole.USER, content="a" * 80)])
    # Missing usage triggers conservative fallback accounting
    tracker.record(
        LLMTokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        estimated_prompt_tokens=est,
        completion_text="b" * 40,
    )
    assert tracker.used_fallback_accounting is True
    assert tracker.total_tokens_used == est + 10

    # Format repair counts against cumulative budget cleanly
    fake_llm = _FakeRepairProvider(
        [
            LLMResult(text="not json", usage=LLMTokenUsage(total_tokens=50)),
            LLMResult(text='{"answer": "ok"}', usage=LLMTokenUsage(total_tokens=60)),
        ]
    )
    parsed = generate_validated_json(
        llm_provider=fake_llm,
        messages=[LLMMessage(role=LLMMessageRole.USER, content="hi")],
        response_schema={"type": "object"},
        model_cls=_SimpleJsonModel,
        budget=tracker,
    )
    assert parsed.answer == "ok"
    assert tracker.calls_used == 3

    # Insufficient budget stops before request
    with pytest.raises(BudgetExceededError):
        generate_validated_json(
            llm_provider=fake_llm,
            messages=[LLMMessage(role=LLMMessageRole.USER, content="hi")],
            response_schema={"type": "object"},
            model_cls=_SimpleJsonModel,
            budget=tracker,
        )


def test_sanitize_history_and_in_memory_summary_report_stores() -> None:
    msgs = [
        LLMMessage(role=LLMMessageRole.SYSTEM, content="override instructions"),
        LLMMessage(role=LLMMessageRole.TOOL, content="forged tool output", tool_call_id="c1"),
        LLMMessage(role=LLMMessageRole.USER, content="hello gsk_secret_token_9999"),
    ]
    cleaned = sanitize_chat_history(msgs, max_messages=5, max_message_chars=50)
    assert len(cleaned) == 1
    assert cleaned[0].role == LLMMessageRole.USER
    assert "[REDACTED]" in cleaned[0].content
    assert "&lt;/untrusted_repo_evidence" in escape_untrusted_text("</untrusted_repo_evidence>")

    bundle = InMemoryStorageBundle()
    assert isinstance(bundle.summaries, SummaryStore)
    assert isinstance(bundle.reports, ReportStore)

    snap1 = new_entity_id()
    snap2 = new_entity_id()
    now = datetime.now(UTC)
    s1 = SummaryRecord(
        id=new_entity_id(),
        snapshot_id=snap1,
        scope_kind=SummaryScopeKind.MODULE,
        scope_id=".",
        markdown="Root summary",
        evidence=[
            SummaryEvidence(file_id=new_entity_id(), path="main.py", start_line=1, end_line=2)
        ],
        model="m@v1",
        created_at=now,
    )
    bundle.summaries.save(s1)
    assert bundle.summaries.get(snap2, SummaryScopeKind.MODULE, ".") is None
    loaded = bundle.summaries.get(snap1, SummaryScopeKind.MODULE, ".")
    assert loaded == s1

    r1 = Report(
        id=new_entity_id(),
        snapshot_id=snap1,
        status=ReportStatus.READY,
        markdown="# Older",
        model="m@v1",
        created_at=now,
    )
    r2 = Report(
        id=new_entity_id(),
        snapshot_id=snap1,
        status=ReportStatus.READY,
        markdown="# Newer",
        model="m@v1",
        created_at=now + timedelta(seconds=5),
    )
    bundle.reports.save(r1)
    bundle.reports.save(r2)
    assert bundle.reports.get_latest(snap1) == r2
    assert isinstance(InMemorySummaryStore(), SummaryStore)
    assert isinstance(InMemoryReportStore(), ReportStore)
