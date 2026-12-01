# `backend/tests/unit/test_llm_retries_and_validation.py`

## Purpose
Offline unit tests verifying Phase 06 `Settings` defaults/bounds, `GroqLLMProvider` single-layer bounded transient retries (with SDK `max_retries=0`), malformed tool argument sentinel detection, empty-choice detection, `ExecutionBudgetTracker` accounting/fallback estimation, 1-shot JSON format repair, history sanitization, and `InMemorySummaryStore` / `InMemoryReportStore`.

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/unit/test_llm_retries_and_validation.py -v`
- **Current status:** `PASSED` (6 tests passed as part of `113 passed in 9.55s` on `2026-12-01`).
