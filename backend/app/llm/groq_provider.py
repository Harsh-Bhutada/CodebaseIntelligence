"""Groq LLM provider adapter implementing the frozen LLMProvider protocol."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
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
from app.core.errors import (
    BudgetExceededError,
    InvalidInputError,
    ProviderUnavailableError,
    redact_secrets,
)

INVALID_TOOL_ARGUMENTS_KEY = "__invalid_tool_arguments__"
_TRANSIENT_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
_NON_TRANSIENT_STATUS_CODES: frozenset[int] = frozenset({400, 401, 403, 404, 422})


def _map_finish_reason(raw: str | None) -> LLMFinishReason:
    mapping = {
        "stop": LLMFinishReason.STOP,
        "tool_calls": LLMFinishReason.TOOL_CALLS,
        "length": LLMFinishReason.LENGTH,
    }
    return mapping.get((raw or "").lower(), LLMFinishReason.STOP)


def parse_tool_call_arguments(raw_args: object) -> dict[str, Any]:
    """Parse tool-call arguments strictly as a JSON object; mark malformed payloads explicitly."""
    if isinstance(raw_args, Mapping):
        return dict(raw_args)
    if raw_args is None or (isinstance(raw_args, str) and not raw_args.strip()):
        return {}
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except (ValueError, TypeError):
            return {
                INVALID_TOOL_ARGUMENTS_KEY: True,
                "error": "Tool call arguments must be valid JSON.",
                "raw_preview": raw_args[:400],
            }
        if isinstance(parsed, dict):
            return parsed
        return {
            INVALID_TOOL_ARGUMENTS_KEY: True,
            "error": "Tool call arguments JSON must decode to an object.",
            "raw_preview": raw_args[:400],
        }
    return {
        INVALID_TOOL_ARGUMENTS_KEY: True,
        "error": f"Unsupported tool argument payload type: {type(raw_args).__name__}",
    }


_BODY_RETRY_HINT_RE = re.compile(
    r"(?i)(?:retryDelay[\"'\s:]+|retry in\s+|try again in\s+)([0-9]+(?:\.[0-9]+)?)\s*s\b"
)


def _extract_retry_after_seconds(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers is None:
        headers = getattr(exc, "headers", None)
    if isinstance(headers, Mapping):
        for key in ("retry-after", "Retry-After"):
            raw = headers.get(key)
            if raw is not None:
                try:
                    seconds = float(str(raw).strip())
                except ValueError:
                    break
                return max(0.0, seconds)

    body_text = getattr(response, "text", None)
    candidates = [str(body_text)] if isinstance(body_text, str) else []
    candidates.append(str(exc))
    for text in candidates:
        match = _BODY_RETRY_HINT_RE.search(text)
        if match:
            try:
                return max(0.0, float(match.group(1)))
            except ValueError:
                return None
    return None


def _is_transient_provider_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        if status_code in _NON_TRANSIENT_STATUS_CODES:
            return False
        if status_code in _TRANSIENT_STATUS_CODES:
            return True

    exc_name = type(exc).__name__.lower()
    if any(
        token in exc_name
        for token in ("authentication", "permission", "badrequest", "validation")
    ):
        return False

    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True

    return any(
        token in exc_name
        for token in (
            "ratelimit",
            "timeout",
            "connection",
            "internalserver",
            "serviceunavailable",
            "apiconnection",
        )
    )


class GroqLLMProvider:
    """Consent-gated Groq provider adapter with single-layer retries and app-controlled tools."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str,
        model: str = "openai/gpt-oss-120b",
        allow_external_llm: bool = False,
        timeout_seconds: int = 30,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        max_retries: int = 2,
        max_retry_delay_seconds: float = 10.0,
        initial_retry_delay_seconds: float = 0.25,
        sleep_fn: Callable[[float], None] | None = None,
        client: Any | None = None,
    ) -> None:
        if max_tokens < 1:
            raise InvalidInputError("max_tokens must be >= 1.")
        if max_retries < 0:
            raise InvalidInputError("max_retries must be >= 0.")
        if max_retry_delay_seconds < 0.0 or initial_retry_delay_seconds < 0.0:
            raise InvalidInputError("Retry delay values must be >= 0.")

        self._secret_key = (
            api_key.get_secret_value() if isinstance(api_key, SecretStr) else str(api_key)
        ).strip()
        self._model = model.strip()
        self._allow_external_llm = allow_external_llm
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._max_retries = max_retries
        self._max_retry_delay_seconds = float(max_retry_delay_seconds)
        self._initial_retry_delay_seconds = float(initial_retry_delay_seconds)
        self._sleep_fn: Callable[[float], None] = sleep_fn or time.sleep
        self._client = client
        self._last_retry_count = 0

    @property
    def model_name(self) -> str:
        """Return the configured Groq model identifier."""
        return self._model

    @property
    def last_retry_count(self) -> int:
        """Return the number of transient retries performed in the most recent generate() call."""
        return self._last_retry_count

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from groq import Groq

        # Disable SDK-level retries (default=2) so GroqLLMProvider controls single-layer backoff.
        self._client = Groq(
            api_key=self._secret_key,
            timeout=float(self._timeout_seconds),
            max_retries=0,
        )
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
        elif response_schema is not None:
            # Only set JSON object mode on tool-less synthesis turns to avoid provider conflicts.
            kwargs["response_format"] = {"type": "json_object"}

        self._last_retry_count = 0
        response = self._call_with_bounded_retries(kwargs)

        choices = getattr(response, "choices", None)
        if not choices:
            raise ProviderUnavailableError("Groq provider returned empty choices.")

        choice = choices[0]
        message = choice.message
        raw_text = str(getattr(message, "content", "") or "")

        parsed_tool_calls: list[LLMToolCall] = []
        for tc in getattr(message, "tool_calls", None) or []:
            raw_args = getattr(tc.function, "arguments", "{}")
            args_dict = parse_tool_call_arguments(raw_args)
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

    def _call_with_bounded_retries(self, kwargs: dict[str, Any]) -> Any:
        client = self._get_client()
        for attempt in range(self._max_retries + 1):
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as exc:
                if attempt >= self._max_retries or not _is_transient_provider_error(exc):
                    self._raise_mapped_error(exc)

                retry_after = _extract_retry_after_seconds(exc)
                backoff = self._initial_retry_delay_seconds * (2**attempt)
                delay = min(
                    self._max_retry_delay_seconds,
                    retry_after if retry_after is not None else backoff,
                )
                self._last_retry_count += 1
                if delay > 0.0:
                    self._sleep_fn(delay)

        raise ProviderUnavailableError(
            "Groq provider failed after bounded retries."
        )  # pragma: no cover

    def _raise_mapped_error(self, exc: Exception) -> None:
        secrets = [self._secret_key] if self._secret_key else []
        safe_msg = redact_secrets(str(exc), extra_secrets=secrets)
        status_code = getattr(exc, "status_code", None)
        exc_name = type(exc).__name__.lower()

        if status_code == 429 or "ratelimit" in exc_name:
            raise BudgetExceededError(
                f"Groq rate or quota limit reached: {safe_msg}"
            ) from exc
        if isinstance(exc, TimeoutError) or "timeout" in exc_name:
            raise ProviderUnavailableError(f"Groq provider timed out: {safe_msg}") from exc
        raise ProviderUnavailableError(f"Groq provider error: {safe_msg}") from exc
