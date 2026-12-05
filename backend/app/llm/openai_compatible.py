"""OpenAI-compatible HTTPS LLM provider adapter implementing the frozen LLMProvider protocol."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlparse

import httpx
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
from app.llm.groq_provider import (
    _extract_retry_after_seconds,
    _is_transient_provider_error,
    _map_finish_reason,
    parse_tool_call_arguments,
)

_TRANSIENT_HTTP_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


class _HttpStatusError(Exception):
    """Internal HTTP error wrapper carrying status code and response headers for retry logic."""

    def __init__(self, status_code: int, message: str, response: httpx.Response) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = response


class OpenAICompatibleLLMProvider:
    """Consent-gated HTTP adapter for OpenAI-compatible endpoints (e.g., Gemini AI Studio)."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: SecretStr | str,
        model: str,
        allow_external_llm: bool = False,
        timeout_seconds: int = 30,
        max_tokens: int = 2048,
        temperature: float = 0.0,
        max_retries: int = 2,
        max_retry_delay_seconds: float = 10.0,
        initial_retry_delay_seconds: float = 0.5,
        sleep_fn: Callable[[float], None] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if max_tokens < 1:
            raise InvalidInputError("max_tokens must be >= 1.")
        if max_retries < 0:
            raise InvalidInputError("max_retries must be >= 0.")
        if max_retry_delay_seconds < 0.0 or initial_retry_delay_seconds < 0.0:
            raise InvalidInputError("Retry delay values must be >= 0.")

        self._base_url = base_url.strip().rstrip("/")
        self._secret_key = (
            api_key.get_secret_value() if isinstance(api_key, SecretStr) else str(api_key)
        ).strip()
        self._model = model.strip()
        self._allow_external_llm = allow_external_llm
        self._timeout_seconds = float(timeout_seconds)
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._max_retries = max_retries
        self._max_retry_delay_seconds = float(max_retry_delay_seconds)
        self._initial_retry_delay_seconds = float(initial_retry_delay_seconds)
        self._sleep_fn: Callable[[float], None] = sleep_fn or time.sleep
        self._transport = transport
        self._client: httpx.Client | None = None
        self._client_lock = threading.Lock()
        self._last_retry_count = 0

    def close(self) -> None:
        """Close the underlying pooled HTTP client if initialized."""
        with self._client_lock:
            if self._client is not None:
                self._client.close()
                self._client = None

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def last_retry_count(self) -> int:
        return self._last_retry_count

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        """Invoke OpenAI-compatible /chat/completions when explicitly permitted."""
        if not self._allow_external_llm:
            raise ProviderUnavailableError(
                "External LLM access is disabled (ALLOW_EXTERNAL_LLM=false)."
            )
        if not self._base_url:
            raise ProviderUnavailableError("LLM_BASE_URL is not configured.")
        if not self._secret_key:
            raise ProviderUnavailableError("LLM_API_KEY is not configured.")
        if not self._model:
            raise ProviderUnavailableError("LLM_MODEL is not configured.")

        payload_messages: list[dict[str, Any]] = []
        for msg in messages:
            item: dict[str, Any] = {"role": msg.role.value, "content": msg.content}
            if msg.tool_call_id:
                item["tool_call_id"] = msg.tool_call_id
            if msg.tool_calls:
                serialized_tcs: list[dict[str, Any]] = []
                for tc in msg.tool_calls:
                    tc_payload: dict[str, Any] = {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    if tc.extra_content is not None:
                        tc_payload["extra_content"] = tc.extra_content
                    serialized_tcs.append(tc_payload)
                item["tool_calls"] = serialized_tcs
            payload_messages.append(item)

        body: dict[str, Any] = {
            "model": self._model,
            "messages": payload_messages,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }
        if tools:
            body["tools"] = [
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
        elif response_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "schema": response_schema,
                },
            }

        self._last_retry_count = 0
        try:
            data = self._post_with_bounded_retries(body)
        except ProviderUnavailableError as exc:
            if (
                response_schema is not None
                and not tools
                and body.get("response_format", {}).get("type") == "json_schema"
                and ("HTTP 400" in str(exc) or "HTTP 422" in str(exc))
            ):
                fallback_body = dict(body)
                fallback_body["response_format"] = {"type": "json_object"}
                data = self._post_with_bounded_retries(fallback_body)
            else:
                raise
        return self._parse_completion_payload(data)

    def _resolve_transport(self) -> httpx.BaseTransport | None:
        if self._transport is not None:
            return self._transport
        parsed = urlparse(self._base_url)
        host = parsed.hostname
        if not host or host in {"localhost", "127.0.0.1", "::1"}:
            return None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            return None
        v6_addrs = [info for info in infos if info[0] == socket.AF_INET6]
        has_v4 = any(info[0] == socket.AF_INET for info in infos)
        if v6_addrs and has_v4:
            family, socktype, proto, _, sockaddr = v6_addrs[0]
            try:
                with socket.socket(family, socktype, proto) as probe:
                    probe.settimeout(1.5)
                    probe.connect(sockaddr)
            except OSError:
                return httpx.HTTPTransport(local_address="0.0.0.0")
        return None

    def _get_client(self) -> httpx.Client:
        with self._client_lock:
            if self._client is None:
                client_kwargs: dict[str, Any] = {"timeout": self._timeout_seconds}
                transport = self._resolve_transport()
                if transport is not None:
                    client_kwargs["transport"] = transport
                self._client = httpx.Client(**client_kwargs)
            return self._client

    def _post_with_bounded_retries(self, body: dict[str, Any]) -> dict[str, Any]:
        endpoint = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._secret_key}",
            "Content-Type": "application/json",
        }
        client = self._get_client()
        for attempt in range(self._max_retries + 1):
            try:
                resp = client.post(endpoint, headers=headers, json=body)
                if resp.status_code >= 400:
                    raise _HttpStatusError(
                        resp.status_code,
                        f"HTTP {resp.status_code}: {resp.text[:800]}",
                        resp,
                    )
                payload = resp.json()
                if not isinstance(payload, dict):
                    raise ProviderUnavailableError(
                        "LLM endpoint returned non-object JSON payload."
                    )
                return payload
            except Exception as exc:
                if isinstance(exc, ProviderUnavailableError):
                    raise
                is_transient = (
                    isinstance(exc, (httpx.TimeoutException, httpx.TransportError))
                    or (
                        isinstance(exc, _HttpStatusError)
                        and exc.status_code in _TRANSIENT_HTTP_STATUSES
                    )
                    or _is_transient_provider_error(exc)
                )
                if is_transient and attempt < self._max_retries:
                    retry_after = _extract_retry_after_seconds(exc)
                    status_code = (
                        exc.status_code
                        if isinstance(exc, _HttpStatusError)
                        else getattr(exc, "status_code", None)
                    )
                    is_capacity_throttle = status_code in (429, 503)
                    base_delay = (
                        max(self._initial_retry_delay_seconds, 4.0)
                        if is_capacity_throttle
                        else self._initial_retry_delay_seconds
                    )
                    exp_delay = base_delay * (2**attempt)
                    delay = retry_after if retry_after is not None else exp_delay
                    clamped = min(max(0.0, delay), self._max_retry_delay_seconds)
                    self._last_retry_count += 1
                    if clamped > 0.0:
                        self._sleep_fn(clamped)
                    continue
                self._raise_mapped_error(exc)

        raise ProviderUnavailableError("LLM request failed after retry attempts.")

    def _raise_mapped_error(self, exc: Exception) -> None:
        safe_msg = redact_secrets(str(exc), extra_secrets=[self._secret_key])
        status = getattr(exc, "status_code", None)
        if status == 429 or "ratelimit" in type(exc).__name__.lower():
            raise BudgetExceededError(
                f"LLM provider rate limit exceeded: {safe_msg}",
                details={"provider": "openai_compatible", "model": self._model},
            ) from exc
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            raise ProviderUnavailableError(
                f"LLM provider request timed out: {safe_msg}",
                details={"provider": "openai_compatible", "model": self._model},
            ) from exc
        raise ProviderUnavailableError(
            f"LLM provider unavailable: {safe_msg}",
            details={"provider": "openai_compatible", "model": self._model},
        ) from exc

    @staticmethod
    def _extract_content_text(raw_content: object) -> str:
        if raw_content is None:
            return ""
        if isinstance(raw_content, str):
            return raw_content
        if isinstance(raw_content, list):
            parts = [
                str(part.get("text", ""))
                for part in raw_content
                if isinstance(part, dict) and part.get("text")
            ]
            return "\n".join(parts)
        return str(raw_content)

    def _parse_completion_payload(self, data: dict[str, Any]) -> LLMResult:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderUnavailableError("LLM endpoint returned empty choices.")

        first_choice = choices[0]
        choice: dict[str, Any] = first_choice if isinstance(first_choice, dict) else {}
        raw_message = choice.get("message")
        message: dict[str, Any] = raw_message if isinstance(raw_message, dict) else {}
        raw_text = self._extract_content_text(message.get("content"))

        parsed_tool_calls: list[LLMToolCall] = []
        raw_tcs = message.get("tool_calls")
        if isinstance(raw_tcs, list):
            for idx, tc in enumerate(raw_tcs):
                if not isinstance(tc, dict):
                    continue
                raw_fn = tc.get("function")
                fn: dict[str, Any] = raw_fn if isinstance(raw_fn, dict) else {}
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                args = parse_tool_call_arguments(fn.get("arguments"))
                tc_id = str(tc.get("id") or f"call_{idx + 1}")
                raw_extra = tc.get("extra_content")
                extra_content = dict(raw_extra) if isinstance(raw_extra, dict) else None
                parsed_tool_calls.append(
                    LLMToolCall(
                        id=tc_id,
                        name=name,
                        arguments=args,
                        extra_content=extra_content,
                    )
                )

        usage_obj = data.get("usage")
        raw_usage: dict[str, Any] = usage_obj if isinstance(usage_obj, dict) else {}
        prompt_tokens = int(raw_usage.get("prompt_tokens") or 0)
        completion_tokens = int(raw_usage.get("completion_tokens") or 0)
        total_tokens = int(raw_usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        usage = LLMTokenUsage(
            prompt_tokens=max(0, prompt_tokens),
            completion_tokens=max(0, completion_tokens),
            total_tokens=max(0, total_tokens),
        )
        finish_reason = _map_finish_reason(
            str(choice.get("finish_reason")) if choice.get("finish_reason") is not None else None
        )
        if parsed_tool_calls and finish_reason == LLMFinishReason.STOP:
            finish_reason = LLMFinishReason.TOOL_CALLS
        return LLMResult(
            text=raw_text,
            tool_calls=parsed_tool_calls,
            usage=usage,
            finish_reason=finish_reason,
        )
