# `backend/app/intelligence/summarizer.py`

## Purpose
Implements bottom-up hierarchical repository summarization (`FILE` -> `MODULE` -> `REPOSITORY`) over frozen storage/graph/provider contracts with canonical directory module grouping (`.` for root files), checkpoint persistence, evidence preservation, coverage tracking, and cumulative budget enforcement.

## Key Symbols & Algorithms
- `canonical_module_scope_id(relative_posix_path)`: maps parent POSIX directory (`"."` for top-level files). Explicitly documented as a static layout heuristic rather than full Python runtime package resolution.
- `SummaryCoverageStats`: tracks `eligible_files`, `summarized_files`, `skipped_or_truncated_files`, `unsupported_language_files`, `unresolved_references_count`, `reused_cached_summaries`, and `partial_coverage`.
- `HierarchicalSummarySummarizer.summarize_snapshot(...)`:
  1. Loads files sorted deterministically by POSIX path; partitions non-Python/empty files out into explicit coverage disclosures.
  2. **FILE pass:** reuses valid checkpoints whose `model` matches `model@prompt_version`; otherwise partitions large files into bounded chunk batches (`<= max_batch_chars`), capping batches per file at `MAX_FILE_CHUNKS_BATCHES = 4` (marking truncation honestly), validates cited line spans strictly against shown excerpts, and checkpoints via `SummaryStore.save`.
  3. **MODULE pass:** groups files by canonical module ID, incorporates `EdgeKind.IMPORTS` context, runs iterative bounded map-reduce batches guaranteeing strict progress (`len >= 2` per reduction step), preserves only verified child `SummaryEvidence` spans, and saves checkpoints.
  4. **REPOSITORY pass:** reduces module summaries + graph totals + coverage metrics into `SummaryRecord(scope_kind=REPOSITORY, scope_id=repo.id)`.

## Security, Limitations & Complexity
- Checks repository `allow_external_llm` consent repeatedly across long-running stages and reserves tokens/calls for final report synthesis via `ExecutionBudgetTracker`.
- Complexity: $O(F + \sum \text{batches})$ sequential bounded LLM passes; deterministic sorting keeps ordering reproducible across runs.

## Interview Questions & Answers
1. **Why save each `FILE` and `MODULE` `SummaryRecord` immediately rather than writing all summaries at the end?**
   Incremental checkpointing lets retries after rate limits or budget exhaustion reuse already-completed `model@version` summaries instead of re-paying for the entire repository.
2. **Why validate higher-level `MODULE` and `REPOSITORY` evidence strictly against child evidence pools?**
   Prevents aggregation steps from inventing synthetic paths or line numbers that never existed in verified child file summaries.
