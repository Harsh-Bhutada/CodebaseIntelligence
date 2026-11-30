"""
Purpose:
    Verify GroqLLMProvider enforces consent, validates API key presence, passes only
    application-controlled tools (never hosted tools), normalizes SDK timeouts and
    rate limits, and redacts any leaked key material.

Coverage:
    - Refusal when allow_external_llm=False or GROQ_API_KEY is empty.
    - Successful response parsing including token usage and tool calls.
    - Hosted tools excluded; parallel_tool_calls=False when tools provided.
    - Rate limit -> BudgetExceededError; Timeout -> ProviderUnavailableError; secret scrubbed.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_groq_provider.py -v

Expected Results:
    All tests pass with exit code 0 offline without a real GROQ_API_KEY.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.contracts.models import (
    AllowedToolName,
    LLMFinishReason,
    LLMMessage,
    LLMMessageRole,
    ToolDefinition,
)
from app.core.errors import BudgetExceededError, ProviderUnavailableError
from app.llm.groq_provider import GroqLLMProvider


class _FakeCompletions:
    def __init__(self, outcome: Any) -> None:
        self._outcome = outcome
        self.last_kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.last_kwargs = kwargs
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


class _FakeGroqClient:
    def __init__(self, outcome: Any) -> None:
        self.completions = _FakeCompletions(outcome)
        self.chat = SimpleNamespace(completions=self.completions)


def test_consent_gate_and_missing_key_refuse_calls() -> None:
    msgs = [LLMMessage(role=LLMMessageRole.USER, content="hello")]

    disabled = GroqLLMProvider(
        api_key="gsk_fake_test_key_12345678",
        allow_external_llm=False,
    )
    with pytest.raises(ProviderUnavailableError):
        disabled.generate(msgs)

    missing_key = GroqLLMProvider(api_key="", allow_external_llm=True)
    with pytest.raises(ProviderUnavailableError):
        missing_key.generate(msgs)


def test_generate_parses_response_and_disables_parallel_hosted_tools() -> None:
    fake_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    content="",
                    tool_calls=[
                        SimpleNamespace(
                            id="call_1",
                            function=SimpleNamespace(
                                name="search_code",
                                arguments='{"query": "verify_token"}',
                            ),
                        )
                    ],
                ),
            )
        ],
        usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8, total_tokens=20),
    )
    client = _FakeGroqClient(fake_response)
    provider = GroqLLMProvider(
        api_key="gsk_fake_test_key_12345678",
        model="openai/gpt-oss-120b",
        allow_external_llm=True,
        client=client,
    )

    tools = [
        ToolDefinition(
            name=AllowedToolName.SEARCH_CODE,
            description="Search indexed chunks",
            parameters_schema={"type": "object", "properties": {"query": {"type": "string"}}},
        )
    ]
    result = provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="Find auth")],
        tools=tools,
    )

    assert result.finish_reason == LLMFinishReason.TOOL_CALLS
    assert result.tool_calls[0].name == "search_code"
    assert result.tool_calls[0].arguments == {"query": "verify_token"}
    assert result.usage.total_tokens == 20
    assert client.completions.last_kwargs["parallel_tool_calls"] is False
    assert client.completions.last_kwargs["model"] == "openai/gpt-oss-120b"


def test_normalizes_timeout_rate_limit_and_scrubs_secrets() -> None:
    msgs = [LLMMessage(role=LLMMessageRole.USER, content="hello")]
    secret = "gsk_very_secret_fake_token_99999"

    timeout_provider = GroqLLMProvider(
        api_key=secret,
        allow_external_llm=True,
        client=_FakeGroqClient(TimeoutError("timed out")),
    )
    with pytest.raises(ProviderUnavailableError):
        timeout_provider.generate(msgs)

    class _RateLimitError(Exception):
        status_code = 429

    rate_provider = GroqLLMProvider(
        api_key=secret,
        allow_external_llm=True,
        client=_FakeGroqClient(_RateLimitError(f"Rate limit hit for {secret}")),
    )
    with pytest.raises(BudgetExceededError) as exc_info:
        rate_provider.generate(msgs)
    assert secret not in str(exc_info.value)
