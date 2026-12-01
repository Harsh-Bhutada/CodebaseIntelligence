"""Token/character execution budgets, history sanitization, and untrusted text escaping."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.contracts.models import LLMMessage, LLMMessageRole, LLMTokenUsage, ToolDefinition
from app.core.errors import BudgetExceededError, InvalidInputError, redact_secrets

_TAG_BREAKOUT_RE = re.compile(
    r"(?i)<(/?)(untrusted_[a-z0-9_]*|snippet)\b"
)


def estimate_text_tokens(text: str) -> int:
    """Conservatively estimate token count (~4 chars/token) for budget pre-checks."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_messages_tokens(
    messages: Sequence[LLMMessage],
    tools: Sequence[ToolDefinition] | None = None,
) -> int:
    """Conservatively estimate prompt tokens including repeated history and tool schemas."""
    total = 8
    for msg in messages:
        total += 6 + estimate_text_tokens(msg.content)
        if msg.tool_call_id:
            total += estimate_text_tokens(msg.tool_call_id)
        for tc in msg.tool_calls:
            args_json = json.dumps(tc.arguments, ensure_ascii=False, sort_keys=True)
            total += 8 + estimate_text_tokens(tc.name) + estimate_text_tokens(args_json)

    if tools:
        schema_text = json.dumps(
            [
                {
                    "name": tool.name.value,
                    "description": tool.description,
                    "parameters": tool.parameters_schema,
                }
                for tool in tools
            ],
            ensure_ascii=False,
        )
        total += estimate_text_tokens(schema_text)
    return total


def escape_untrusted_text(text: str, *, extra_secrets: Sequence[str] = ()) -> str:
    """Redact secrets and neutralize evidence delimiter breakout sequences inside repo data."""
    if not text:
        return ""
    redacted = redact_secrets(text, extra_secrets=extra_secrets)
    return _TAG_BREAKOUT_RE.sub(r"&lt;\1\2", redacted)


def sanitize_chat_history(
    history: Sequence[LLMMessage] | None,
    *,
    max_messages: int = 20,
    max_message_chars: int = 4000,
    extra_secrets: Sequence[str] = (),
) -> list[LLMMessage]:
    """Filter client history to bounded USER/ASSISTANT turns only; strip SYSTEM/TOOL injection."""
    if not history or max_messages <= 0:
        return []

    sanitized: list[LLMMessage] = []
    for item in history[-max_messages:]:
        if item.role not in (LLMMessageRole.USER, LLMMessageRole.ASSISTANT):
            continue
        clean_content = redact_secrets(item.content, extra_secrets=extra_secrets).strip()
        if not clean_content:
            continue
        if len(clean_content) > max_message_chars:
            clean_content = clean_content[:max_message_chars]
        sanitized.append(LLMMessage(role=item.role, content=clean_content))
    return sanitized


@dataclass
class ExecutionBudgetTracker:
    """Tracks cumulative LLM call count and input/output token consumption against hard caps."""

    max_calls: int
    max_total_tokens: int
    calls_used: int = 0
    prompt_tokens_used: int = 0
    completion_tokens_used: int = 0
    total_tokens_used: int = 0
    used_fallback_accounting: bool = False

    def __post_init__(self) -> None:
        if self.max_calls < 1:
            raise InvalidInputError("ExecutionBudgetTracker.max_calls must be >= 1.")
        if self.max_total_tokens < 1:
            raise InvalidInputError("ExecutionBudgetTracker.max_total_tokens must be >= 1.")

    @property
    def remaining_calls(self) -> int:
        """Return remaining LLM request slots in the current operation budget."""
        return max(0, self.max_calls - self.calls_used)

    @property
    def remaining_tokens(self) -> int:
        """Return remaining cumulative tokens in the current operation budget."""
        return max(0, self.max_total_tokens - self.total_tokens_used)

    def can_afford(
        self,
        estimated_input_tokens: int,
        *,
        min_output_tokens: int = 128,
        reserve_tokens: int = 0,
        reserve_calls: int = 0,
    ) -> bool:
        """Return True if remaining call slots and token headroom cover request plus reserves."""
        if self.calls_used + 1 + max(0, reserve_calls) > self.max_calls:
            return False
        projected = (
            self.total_tokens_used
            + max(0, estimated_input_tokens)
            + max(0, min_output_tokens)
            + max(0, reserve_tokens)
        )
        return projected <= self.max_total_tokens

    def require_afford(
        self,
        estimated_input_tokens: int,
        *,
        min_output_tokens: int = 128,
        reserve_tokens: int = 0,
        reserve_calls: int = 0,
        operation: str = "llm_generation",
    ) -> None:
        """Raise BudgetExceededError if the next LLM call would exceed cumulative limits."""
        if self.can_afford(
            estimated_input_tokens,
            min_output_tokens=min_output_tokens,
            reserve_tokens=reserve_tokens,
            reserve_calls=reserve_calls,
        ):
            return
        raise BudgetExceededError(
            f"Execution budget exhausted before {operation}.",
            details={
                "calls_used": self.calls_used,
                "max_calls": self.max_calls,
                "total_tokens_used": self.total_tokens_used,
                "max_total_tokens": self.max_total_tokens,
            },
        )

    def record(
        self,
        usage: LLMTokenUsage,
        *,
        estimated_prompt_tokens: int,
        completion_text: str,
    ) -> None:
        """Record provider-reported usage, falling back conservatively when usage is missing."""
        self.calls_used += 1
        reported_prompt = max(0, int(usage.prompt_tokens))
        reported_completion = max(0, int(usage.completion_tokens))
        reported_total = max(0, int(usage.total_tokens))

        if reported_total > 0 or (reported_prompt + reported_completion) > 0:
            prompt_delta = reported_prompt if reported_prompt > 0 else estimated_prompt_tokens
            completion_delta = (
                reported_completion
                if reported_completion > 0
                else max(0, reported_total - prompt_delta)
            )
            total_delta = (
                reported_total if reported_total > 0 else (prompt_delta + completion_delta)
            )
        else:
            self.used_fallback_accounting = True
            prompt_delta = max(0, estimated_prompt_tokens)
            completion_delta = estimate_text_tokens(completion_text)
            total_delta = prompt_delta + completion_delta

        self.prompt_tokens_used += prompt_delta
        self.completion_tokens_used += completion_delta
        self.total_tokens_used += total_delta
