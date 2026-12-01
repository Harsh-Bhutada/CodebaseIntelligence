# Phase 06 Report — Advanced AI Intelligence (Summaries, Reports & Controlled Tool Orchestration)

- **Status:** `VERIFIED` *(2026-12-01 — 113 backend pytest passed in 9.55s, Ruff clean, Mypy clean across 52 source files)*
- **Authoritative Baseline:** Verified Phase 00–05 workspace state
- **Modified Scope Policy:** `backend/app/llm/` and `backend/app/intelligence/` (+ approved cross-ownership additions in `backend/app/core/config.py`, `backend/.env.example`, and `backend/app/storage/memory.py`). `app/main.py` and `app/api/health.py` remain unchanged until Phase 08.

## 1. File Inventory

### Created (`CREATE`)
- `backend/app/intelligence/budgets.py` — `ExecutionBudgetTracker`, token estimators, `sanitize_chat_history`, `escape_untrusted_text`.
- `backend/app/intelligence/prompts.py` — versioned system prompts, JSON schemas, Pydantic validators, `build_model_version_key`, `generate_validated_json`.
- `backend/app/intelligence/tools.py` — `ObservedSpanTracker`, `_serialize_bounded_json`, `SnapshotToolRegistry` (all 6 `AllowedToolName` read-only tools).
- `backend/app/intelligence/orchestrator.py` — `ToolCallingOrchestrator` implementing frozen `Orchestrator`.
- `backend/app/intelligence/summarizer.py` — `HierarchicalSummarySummarizer` (`FILE` -> `MODULE` -> `REPOSITORY`), `canonical_module_scope_id` (`.` for root), `SummaryCoverageStats`.
- `backend/app/intelligence/reporter.py` — `HierarchicalSummaryService` implementing frozen `SummaryService`.
- `backend/app/llm/__init__.py` & `backend/tests/unit/{test_llm_retries_and_validation.py,test_tool_orchestrator.py,test_hierarchical_summarizer_and_reports.py}` & `backend/tests/integration/test_phase06_intelligence_postgres.py`.
- 1:1 mirrored technical documentation under `documentation/code/backend/...` for all created/modified files.

### Modified (`REPLACE`)
- `backend/app/llm/groq_provider.py` — single-layer bounded transient retries (`max_retries=0` on Groq SDK client), `Retry-After` cap, `INVALID_TOOL_ARGUMENTS_KEY` malformed tool-JSON sentinel, empty choices check, tool-less `response_format` separation.
- `backend/app/intelligence/__init__.py` — exports Phase 06 intelligence classes & helpers while preserving `BaselineRAGOrchestrator`.
- Approved cross-ownership additions: `backend/app/core/config.py`, `backend/.env.example`, `backend/app/storage/memory.py` (`InMemorySummaryStore`, `InMemoryReportStore`, `InMemoryStorageBundle.summaries/.reports`).
- Shared docs: `ARCHITECTURE.md`, `project_manifest.md`.

## 2. Dependencies
- **Zero new external PyPI packages** and no new local model downloads added.

## 3. Architecture & Safeguard Summary

1. **Tool Registry & Observed-Span Citation Grounding:** `SnapshotToolRegistry` enforces `AllowedToolName` + `extra="forbid"` Pydantic args, server-side `snapshot_id` injection, and bounded JSON serialization *before* `json.dumps`. `ObservedSpanTracker` records the exact non-truncated `[shown_start, shown_end]` intervals shown to the model per chunk; citations outside shown excerpts are rejected and unsupported structured `claims` are stripped (`unsupported_claims_removed`).
2. **Bounded Tool Loop & Budgets:** `ToolCallingOrchestrator` preserves group-safe context trimming (`[ASSISTANT, TOOL...]` groups kept intact), halts consecutive invalid tool loops (`max_consecutive_invalid_tool_calls=3`), and reserves `reserved_synthesis_tokens` + 1 call slot before tool rounds so final tool-disabled (`tools=None`) synthesis can complete cleanly.
3. **Hierarchical Map-Reduce Summarization & Report Caching:** Summarizes bottom-up (`FILE` -> `MODULE` with `.` root heuristic -> `REPOSITORY`) with incremental checkpoints cached under `<model>@<summary_prompt_version>`. Missing coverage, unsupported languages, truncated files, and unresolved graph references are explicitly disclosed in `Report` Markdown with HTML escaping (`html.escape`) for safe UI rendering. Failed regenerations preserve any prior `READY` `Report` without shadowing under `ReportStore.get_latest`.

## 4. Phase 07 & Phase 08 Integration Notes
- **Phase 07 Frontend Rendering:** Treat `ReportResponseDTO.markdown` and Q&A `Answer` prose as untrusted user/repository content; render Markdown safely without permitting raw HTML script execution.
- **Phase 08 Backend Wiring:** Instantiate `ToolCallingOrchestrator` and `HierarchicalSummaryService` from `Settings` (`max_tool_rounds`, `max_tool_calls_per_turn`, `llm_max_retries`, `max_summary_llm_calls`, `max_summary_total_tokens`, `summary_prompt_version`) alongside `PostgresStorageBundle` and `SnapshotAwareRetriever`. Keep `BaselineRAGOrchestrator` preserved intact for Phase 10 comparative evaluation.

## 5. Verification Status & Known Limitations
- **Status:** `VERIFIED` (`2026-12-01`):
  - `.venv\Scripts\ruff.exe check app tests migrations` -> **All checks passed!**
  - `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 52 source files**
  - `.venv\Scripts\python.exe -m pytest tests -v` -> **113 passed in 9.55s** (0 failed, 0 skipped, including all Phase 06 unit tests and PostgreSQL 16.16 `codeintel_test` integration test).
- **Known Limitations:** Character/4 token estimates when provider `usage` is missing are conservative heuristics; directory module grouping (`.`) is a static layout heuristic; prompt-injection safeguards reduce risk via application-level authorization and span checking rather than guaranteeing perfect LLM compliance; automated tests use deterministic fake/mocked LLM responses (not live Groq quality verification).
- **Optional Live Groq Smoke Test:** Configured manually outside automated CI only when `ALLOW_EXTERNAL_LLM=true`, `GROQ_API_KEY` is set in untracked `backend/.env`, and target repository has `allow_external_llm=True`.

## 6. Context Required for Next Phase
- **Next eligible phases:** Phase 07 (`prompts/07-frontend.md`); Phase 08 (`prompts/08-api.md`) once Phases 05–07 are verified.
- **Phase 06 files for downstream phases:** `backend/app/intelligence/{budgets.py,prompts.py,tools.py,orchestrator.py,summarizer.py,reporter.py,baseline_rag.py}`, `backend/app/llm/groq_provider.py`, `backend/app/storage/memory.py`, `backend/app/core/config.py`, `project_manifest.md`.
- **Phase 06 verification:** Complete (`VERIFIED`). Phase 07 is ready to start.
