"""Groq LLM provider adapter implementing the frozen LLMProvider protocol."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import SecretStr

from app.contracts.models import (
    LLMFinishReason,
    LLMMessage,
    LLMResult,
    LLMTokenUsage,
    LLMToolCall,
    ToolDefinition,
)
from app.core.errors import BudgetExceededError, ProviderUnavailableError, redact_secrets


def _map_finish_reason(raw: str | None) -> LLMFinishReason:
    mapping = {
        "stop": LLMFinishReason.STOP,
        "tool_calls": LLMFinishReason.TOOL_CALLS,
        "length": LLMFinishReason.LENGTH,
    }
    return mapping.get((raw or "").lower(), LLMFinishReason.STOP)


class GroqLLMProvider:
    """Consent-gated Groq provider adapter using sequential app-controlled tools."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str,
        model: str = "openai/gpt-oss-120b",
        allow_external_llm: bool = False,
        timeout_seconds: int = 30,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        client: Any | None = None,
    ) -> None:
        self._secret_key = (
            api_key.get_secret_value() if isinstance(api_key, SecretStr) else str(api_key)
        ).strip()
        self._model = model.strip()
        self._allow_external_llm = allow_external_llm
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from groq import Groq

        self._client = Groq(api_key=self._secret_key, timeout=float(self._timeout_seconds))
        return self._client

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        """Invoke Groq chat completions when explicitly permitted and configured."""
        if not self._allow_external_llm:
            raise ProviderUnavailableError(
                "External LLM access is disabled (ALLOW_EXTERNAL_LLM=false)."
            )
        if not self._secret_key:
            raise ProviderUnavailableError("GROQ_API_KEY is not configured.")
        if not self._model:
            raise ProviderUnavailableError("GROQ_MODEL is not configured.")

        payload_messages: list[dict[str, Any]] = []
        for msg in messages:
            item: dict[str, Any] = {"role": msg.role.value, "content": msg.content}
            if msg.tool_call_id:
                item["tool_call_id"] = msg.tool_call_id
            if msg.tool_calls:
                item["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in msg.tool_calls
                ]
            payload_messages.append(item)

        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": payload_messages,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }

        if tools:
            # Application-controlled sequential function tools only; never hosted tools.
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name.value,
                        "description": tool.description,
                        "parameters": tool.parameters_schema,
                    },
                }
                for tool in tools
            ]
            kwargs["parallel_tool_calls"] = False

        if response_schema is not None:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            client = self._get_client()
            response = client.chat.completions.create(**kwargs)
        except TimeoutError as exc:
            raise ProviderUnavailableError("Groq provider request timed out.") from exc
        except Exception as exc:
            self._raise_mapped_error(exc)

        choice = response.choices[0]
        message = choice.message
        raw_text = str(getattr(message, "content", "") or "")

        parsed_tool_calls: list[LLMToolCall] = []
        for tc in getattr(message, "tool_calls", None) or []:
            raw_args = getattr(tc.function, "arguments", "{}") or "{}"
            try:
                args_dict = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (ValueError, TypeError):
                args_dict = {}
            parsed_tool_calls.append(
                LLMToolCall(
                    id=str(tc.id),
                    name=str(tc.function.name),
                    arguments=args_dict,
                )
            )

        raw_usage = getattr(response, "usage", None)
        usage = LLMTokenUsage(
            prompt_tokens=int(getattr(raw_usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(raw_usage, "completion_tokens", 0) or 0),
            total_tokens=int(getattr(raw_usage, "total_tokens", 0) or 0),
        )
        return LLMResult(
            text=raw_text,
            tool_calls=parsed_tool_calls,
            usage=usage,
            finish_reason=_map_finish_reason(getattr(choice, "finish_reason", None)),
        )

    def _raise_mapped_error(self, exc: Exception) -> None:
        secrets = [self._secret_key] if self._secret_key else []
        safe_msg = redact_secrets(str(exc), extra_secrets=secrets)
        status_code = getattr(exc, "status_code", None)
        exc_name = type(exc).__name__.lower()

        if status_code == 429 or "ratelimit" in exc_name:
            raise BudgetExceededError(
                f"Groq rate or quota limit reached: {safe_msg}"
            ) from exc
        if "timeout" in exc_name:
            raise ProviderUnavailableError(f"Groq provider timed out: {safe_msg}") from exc
        raise ProviderUnavailableError(f"Groq provider error: {safe_msg}") from exc
