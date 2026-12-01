# `backend/app/intelligence/budgets.py`

## Purpose
Implements cumulative character/token execution budgets (`ExecutionBudgetTracker`), conservative pre-request prompt/tool token estimation (`estimate_messages_tokens`), client chat history sanitization (`sanitize_chat_history`), and delimiter escaping (`escape_untrusted_text`).

## Crucial Classes & Functions
- `estimate_text_tokens(text: str) -> int` and `estimate_messages_tokens(messages, tools)`: conservatively estimates prompt tokens (~4 chars/token) across repeated conversation history turns and active tool schemas.
- `ExecutionBudgetTracker`:
  - Enforces hard cumulative limits across `max_calls` and `max_total_tokens` (including tool rounds, retries, format repairs, and synthesis).
  - Supports `reserve_tokens` and `reserve_calls` inside `can_afford` / `require_afford` so intermediate rounds halt cleanly before exhausting final synthesis capacity.
  - Uses provider-reported `LLMTokenUsage` when non-zero and automatically activates conservative character-based fallback accounting (`used_fallback_accounting=True`) if provider usage is absent/zero.
- `sanitize_chat_history`: strips caller-injected `SYSTEM` / `TOOL` role entries, clips messages to `max_message_chars`, bounds history length, and scrubs secrets via `redact_secrets`.
- `escape_untrusted_text`: scrubs configured secrets and escapes `<untrusted_*` / `<snippet` tag breakout sequences inside repository text and tool outputs.

## Limitations & Security Trade-offs
- Character-based estimation (`ceil(len / 4)`) approximates BPE tokenization rather than running a model-specific tokenizer locally; real provider accounting overrides estimates whenever returned.
- Prompt delimiters reduce accidental instruction injection inside untrusted source text but are **not** a standalone security boundary; true enforcement lives in `SnapshotToolRegistry` allowlisting and span verification.

## Interview Questions & Answers
1. **Why account for repeated conversation history in `estimate_messages_tokens` on every tool round?**
   Stateless chat-completion APIs re-send prior system, history, assistant tool-call, and tool-output messages on every round, causing token growth approximately quadratic in tool round count unless budgeted cumulatively.
2. **Why reserve `reserve_tokens` and `reserve_calls` before launching additional tool rounds?**
   Without reserving synthesis headroom, a loop could consume 100% of allowed tokens/calls gathering evidence and fail right before producing a grounded answer.
