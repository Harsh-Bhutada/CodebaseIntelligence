# `backend/app/llm/groq_provider.py`

## Purpose
Implements the frozen `LLMProvider` protocol for Groq (`openai/gpt-oss-120b` default) with explicit consent gating, single-layer bounded transient retries, sequential application-controlled tools, malformed tool-argument detection, empty-choice checks, and secret redaction.

## Security & Control Flow
- `model_name` & `last_retry_count` properties expose configured model identity and retry telemetry cleanly without breaking `LLMProvider`.
- `_get_client()`: passes `max_retries=0` to `groq.Groq(...)` so SDK retries do not multiply application retries.
- `generate(messages, tools=None, response_schema=None) -> LLMResult`:
  - Refuses external calls if `allow_external_llm` is `False` or `api_key` is empty (`ProviderUnavailableError`).
  - Converts only application `ToolDefinition`s with `parallel_tool_calls=False`; never enables hosted tools; only passes `response_format={"type": "json_object"}` on tool-less turns (`not tools`).
  - `parse_tool_call_arguments`: flags malformed or non-dict JSON arguments with `INVALID_TOOL_ARGUMENTS_KEY` instead of silently returning `{}`.
  - Retries ONLY transient errors (408/429/5xx/timeouts/connection errors) up to `max_retries` (respecting `Retry-After` clamped by `max_retry_delay_seconds`), never retrying consent/401/400 errors.
  - Maps rate limits (429) to `BudgetExceededError` and timeouts/SDK errors/empty choices to `ProviderUnavailableError` with `redact_secrets`.
- Tested offline with fake Groq clients in `backend/tests/unit/test_groq_provider.py` and `backend/tests/unit/test_llm_retries_and_validation.py`.

## Interview Questions & Answers
1. **Why disable `parallel_tool_calls` and hosted provider tools?**
   Sequential, application-controlled tool calls keep tool-round budgets, argument validation, and snapshot-scope enforcement deterministic on the server.
