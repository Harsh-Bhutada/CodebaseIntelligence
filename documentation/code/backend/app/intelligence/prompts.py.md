# `backend/app/intelligence/prompts.py`

## Purpose
Centralizes versioned Phase 06 prompt templates (including recommended beginner entrypoint-to-internals ordering for `important_files` inside `REPORT_SYNTHESIS_SYSTEM_PROMPT`), cache version identity (`build_model_version_key`), strict JSON schemas, Pydantic payload validators (`QAAnswerPayload`, `SummaryDraftPayload`, `ReportDraftPayload`), and 1-shot budget-aware schema repair (`generate_validated_json`).

## Key Symbols & Logic
- `DEFAULT_SUMMARY_PROMPT_VERSION = "p06-v1"` & `build_model_version_key(model_name, prompt_version) -> str`: constructs canonical `<model>@<version>` identity (`<= 255` chars) stored in `SummaryRecord.model` and `Report.model`. Any material prompt/schema/aggregation change requires bumping this version.
- `generate_validated_json(...)`: executes tool-less `llm_provider.generate(..., tools=None, response_schema=...)`, records `ExecutionBudgetTracker` usage, decodes JSON (`extract_json_object`), validates against Pydantic, and allows **at most 1** format-repair retry when sufficient budget remains without adding new claims or citations.

## Security & Limitations
- All untrusted repository inputs, AST names, and summaries are framed inside `<untrusted_repo_evidence>` blocks with explicit system instructions separating data from control rules.

## Interview Questions & Answers
1. **Why include `@<prompt_version>` inside `SummaryRecord.model` and `Report.model`?**
   Reusing frozen database columns (`String(255)`) avoids unscheduled schema migrations while ensuring changing prompt templates or output schemas cleanly invalidates stale cached summaries on re-generation.
2. **Why limit schema format repair to one attempt inside the cumulative budget?**
   Unbounded retries against malformed model responses waste quota and mask persistent model incompatibility.
