# `backend/app/intelligence/orchestrator.py`

## Purpose
Implements `ToolCallingOrchestrator` satisfying the frozen `Orchestrator` protocol (`answer(snapshot_id, question, history=None) -> Answer`) using a single bounded tool-calling loop, double consent verification, group-safe context window trimming, and claim-level citation verification.

## Orchestration Flow
1. Validates non-empty question, `SnapshotStatus.READY`, and `Repository.allow_external_llm is True` before retrieval or provider calls.
2. Sanitizes caller `history` (`USER`/`ASSISTANT` roles only) and builds initial context within `max_context_chars`.
3. Loops up to `max_tool_rounds` (checking `ExecutionBudgetTracker` with `reserve_tokens` and `reserve_calls=1` so final synthesis retains budget):
   - Sends tool schemas (`tools` without `response_format`), executes sequential tool calls via `SnapshotToolRegistry`, wraps tool outputs in `<untrusted_repo_evidence>`, trims oldest complete history or assistant+tool groups safely when exceeding `max_context_chars`, and halts after `max_consecutive_invalid_tool_calls`.
   - If the model returns final non-tool text matching `QAAnswerPayload`, validates citations immediately.
4. On round/call/token reserve limit with observed evidence, runs one tool-disabled final synthesis (`tools=None`, `response_schema=QA_ANSWER_RESPONSE_SCHEMA`).
5. `_build_verified_answer` validates every cited `(chunk_id, start_line, end_line)` against BOTH `ObservedSpanTracker` and authoritative `ChunkStore` + `FileStore`, strips unsupported structured `claims`, and forces `insufficient_evidence=True` / qualified abstention if zero verified citations remain.

## Limitations & Security
- Citation verification ensures referenced file IDs, canonical paths, and observed line ranges match authoritative snapshot data; it does not semantically prove every prose inference between cited facts.

## Interview Questions & Answers
1. **Why trim complete `[ASSISTANT(tool_calls), TOOL...]` groups rather than single messages when context overflows?**
   Removing an assistant tool-call message while leaving its `TOOL` reply orphaned violates provider message-sequencing contracts and triggers HTTP 400 errors.
2. **What happens if the model returns prose with fabricated chunk IDs?**
   `_build_verified_answer` drops the invalid citations, removes unsupported claims (or overrides unsupported prose with explicit abstention if zero valid citations survive), and records `"dropped_invalid_citation"` + `"unsupported_answer_abstained"`.
