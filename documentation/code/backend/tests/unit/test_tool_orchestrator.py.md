# `backend/tests/unit/test_tool_orchestrator.py`

## Purpose
Offline unit tests verifying `ToolCallingOrchestrator` scripted multi-round tool calls (`search_code` -> `get_symbol` -> `get_call_graph` -> `get_module_summary` -> final JSON), allowlist enforcement, strict Pydantic argument validation, cross-snapshot isolation, truncated-excerpt observed-span citation rejection, unsupported claim stripping, round/budget limits with `tools=None` synthesis, consent enforcement, and prompt-injection escaping.

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/unit/test_tool_orchestrator.py -v`
- **Current status:** `PASSED` (4 tests passed as part of `113 passed in 9.55s` on `2026-12-01`).
