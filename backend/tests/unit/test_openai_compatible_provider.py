"""Unit tests for OpenAICompatibleLLMProvider, consent/config gates, retries, and wiring."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.api.dependencies import build_llm_provider, resolve_active_llm_model
from app.api.health import default_llm_provider_probe
from app.api.schemas import DependencyState
from app.contracts.models import (
    AllowedToolName,
    LLMFinishReason,
    LLMMessage,
    LLMMessageRole,
    ToolDefinition,
)
from app.core.config import Settings
from app.core.errors import BudgetExceededError, ProviderUnavailableError
from app.llm.groq_provider import INVALID_TOOL_ARGUMENTS_KEY, GroqLLMProvider
from app.llm.openai_compatible import OpenAICompatibleLLMProvider


def test_openai_compatible_consent_and_required_config_guards() -> None:
    msgs = [LLMMessage(role=LLMMessageRole.USER, content="hi")]

    disabled = OpenAICompatibleLLMProvider(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key="AIza_fake_test_key_123",
        model="gemini-2.5-flash",
        allow_external_llm=False,
    )
    with pytest.raises(ProviderUnavailableError, match="ALLOW_EXTERNAL_LLM=false"):
        disabled.generate(msgs)

    missing_url = OpenAICompatibleLLMProvider(
        base_url="",
        api_key="AIza_fake_test_key_123",
        model="gemini-2.5-flash",
        allow_external_llm=True,
    )
    with pytest.raises(ProviderUnavailableError, match="LLM_BASE_URL"):
        missing_url.generate(msgs)

    missing_key = OpenAICompatibleLLMProvider(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key="",
        model="gemini-2.5-flash",
        allow_external_llm=True,
    )
    with pytest.raises(ProviderUnavailableError, match="LLM_API_KEY"):
        missing_key.generate(msgs)


def test_openai_compatible_tool_calling_and_json_mode() -> None:
    captured_bodies: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_bodies.append(body)
        if body.get("tools"):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "extra_content": {
                                            "google": {"thought_signature": "sig_abc"}
                                        },
                                        "function": {
                                            "name": "search_code",
                                            "arguments": '{"query": "Signer"}',
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12, "total_tokens": 62},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": [{"type": "text", "text": '{"answer":"ok"}'}]},
                    }
                ],
                "usage": {"prompt_tokens": 40, "completion_tokens": 8, "total_tokens": 48},
            },
        )

    provider = OpenAICompatibleLLMProvider(
        base_url="https://example.invalid/v1beta/openai",
        api_key="AIza_fake_test_key_456",
        model="gemini-2.5-flash",
        allow_external_llm=True,
        transport=httpx.MockTransport(_handler),
    )

    tools = [
        ToolDefinition(
            name=AllowedToolName.SEARCH_CODE,
            description="Search snippets",
            parameters_schema={"type": "object", "properties": {"query": {"type": "string"}}},
        )
    ]
    res1 = provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="Find Signer")],
        tools=tools,
        response_schema={"type": "object"},
    )
    assert res1.finish_reason == LLMFinishReason.TOOL_CALLS
    assert res1.tool_calls[0].arguments == {"query": "Signer"}
    assert res1.tool_calls[0].extra_content == {"google": {"thought_signature": "sig_abc"}}
    assert "response_format" not in captured_bodies[0]

    res_followup = provider.generate(
        [
            LLMMessage(role=LLMMessageRole.USER, content="Find Signer"),
            LLMMessage(role=LLMMessageRole.ASSISTANT, content="", tool_calls=res1.tool_calls),
            LLMMessage(role=LLMMessageRole.TOOL, tool_call_id="call_1", content="found"),
        ],
        tools=tools,
    )
    assert res_followup.finish_reason == LLMFinishReason.TOOL_CALLS
    assert captured_bodies[1]["messages"][1]["tool_calls"][0]["extra_content"] == {
        "google": {"thought_signature": "sig_abc"}
    }

    res2 = provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="Synthesize")],
        tools=None,
        response_schema={"type": "object"},
    )
    assert res2.finish_reason == LLMFinishReason.STOP
    assert res2.text == '{"answer":"ok"}'
    assert captured_bodies[2]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "structured_output", "schema": {"type": "object"}},
    }


def test_openai_compatible_falls_back_to_json_object_when_json_schema_rejected() -> None:
    seen_formats: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_formats.append(body["response_format"])
        if body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, text="json_schema response_format unsupported")
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    provider = OpenAICompatibleLLMProvider(
        base_url="https://example.invalid/v1",
        api_key="sk_fake",
        model="local-model",
        allow_external_llm=True,
        transport=httpx.MockTransport(_handler),
    )
    res = provider.generate(
        [LLMMessage(role=LLMMessageRole.USER, content="hi")],
        response_schema={"type": "object"},
    )
    assert res.text == '{"ok": true}'
    assert [fmt["type"] for fmt in seen_formats] == ["json_schema", "json_object"]


def test_openai_compatible_retries_rate_limit_and_scrubs_secrets() -> None:
    attempts = 0
    sleeps: list[float] = []
    secret = "AIza_super_secret_should_never_leak"

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "12"}, text="quota paused")
        return httpx.Response(429, text=f"rate limit for {secret}")

    provider = OpenAICompatibleLLMProvider(
        base_url="https://example.invalid/v1beta/openai",
        api_key=secret,
        model="gemini-2.5-flash",
        allow_external_llm=True,
        max_retries=1,
        max_retry_delay_seconds=5.0,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(_handler),
    )
    with pytest.raises(BudgetExceededError) as exc_info:
        provider.generate([LLMMessage(role=LLMMessageRole.USER, content="hi")])

    assert sleeps == [5.0]
    assert provider.last_retry_count == 1
    assert secret not in str(exc_info.value)
    _ = INVALID_TOOL_ARGUMENTS_KEY


def test_settings_provider_factory_switches_between_groq_and_openai_compatible() -> None:
    groq_cfg = Settings(
        _env_file=None,
        allow_external_llm=True,
        groq_api_key="gsk_fake_123",
    )
    assert isinstance(build_llm_provider(groq_cfg), GroqLLMProvider)
    assert resolve_active_llm_model(groq_cfg) == "openai/gpt-oss-120b"
    assert default_llm_provider_probe(groq_cfg) == DependencyState.UNAVAILABLE

    gemini_cfg = Settings(
        _env_file=None,
        allow_external_llm=True,
        llm_provider="openai_compatible",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_api_key="AIza_fake_123",
        llm_model="gemini-2.5-flash",
    )
    built = build_llm_provider(gemini_cfg)
    assert isinstance(built, OpenAICompatibleLLMProvider)
    assert resolve_active_llm_model(gemini_cfg) == "gemini-2.5-flash"
    assert default_llm_provider_probe(gemini_cfg) == DependencyState.UNAVAILABLE

    unconfigured_gemini = Settings(
        _env_file=None,
        allow_external_llm=True,
        llm_provider="openai_compatible",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_api_key="",
        llm_model="gemini-2.5-flash",
    )
    assert default_llm_provider_probe(unconfigured_gemini) == DependencyState.NOT_CONFIGURED


def test_openai_compatible_parses_google_body_retry_delay_and_uses_429_backoff() -> None:
    attempts = 0
    sleeps: list[float] = []

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                429,
                json=[
                    {
                        "error": {
                            "code": 429,
                            "message": "Quota exceeded. Please retry in 24.5s.",
                        }
                    }
                ],
            )
        if attempts == 2:
            return httpx.Response(429, text="rate limited without retry hint")
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
            },
        )

    provider = OpenAICompatibleLLMProvider(
        base_url="https://example.invalid/v1beta/openai",
        api_key="AIza_fake",
        model="gemini-3.5-flash-lite",
        allow_external_llm=True,
        max_retries=3,
        max_retry_delay_seconds=60.0,
        sleep_fn=sleeps.append,
        transport=httpx.MockTransport(_handler),
    )
    res = provider.generate([LLMMessage(role=LLMMessageRole.USER, content="hi")])
    assert res.text == "ok"
    assert sleeps == [24.5, 8.0]  # 24.5s body hint, then 4.0 * 2^1 backoff on attempt index 1
