# `backend/app/llm/groq_provider.py`

## Purpose
Implements the frozen `LLMProvider` protocol for Groq (`openai/gpt-oss-120b` default) with explicit consent gating, sequential application-controlled tools, error normalization, and secret redaction.

## Security & Control Flow
- `generate(messages, tools=None, response_schema=None) -> LLMResult`:
  - Refuses external calls if `allow_external_llm` is `False` or `api_key` is empty (`ProviderUnavailableError`).
  - Converts only application `ToolDefinition`s with `parallel_tool_calls=False`; never enables hosted code execution or browsing tools.
  - Maps rate limits (429) to `BudgetExceededError` and timeouts/SDK errors to `ProviderUnavailableError` with `redact_secrets`.
- Tested offline with a fake Groq client in `backend/tests/unit/test_groq_provider.py`.

## Interview Questions & Answers
1. **Why disable `parallel_tool_calls` and hosted provider tools?**
   Sequential, application-controlled tool calls keep tool-round budgets, argument validation, and snapshot-scope enforcement deterministic on the server.
