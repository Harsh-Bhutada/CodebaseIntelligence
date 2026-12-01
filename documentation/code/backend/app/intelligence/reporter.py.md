# `backend/app/intelligence/reporter.py`

## Purpose
Implements the frozen `SummaryService` protocol (`HierarchicalSummaryService.generate(snapshot_id) -> Report`), orchestrating concurrency locking, double external-LLM consent checks, hierarchical summarization, verified JSON-to-Markdown report rendering, HTML escaping, and non-destructive failure handling.

## Crucial Logic & Edge Guards
- **Concurrency & Consent Guard:** Acquires a per-`snapshot_id` `threading.Lock` and verifies `SnapshotStatus.READY` and `Repository.allow_external_llm is True` *before* checking cache or invoking any provider.
- **Cache Identity:** Reuses `Report` from `ReportStore.get_latest(snapshot_id)` only when `status == READY`, non-empty `markdown`, and `model == "<model>@<prompt_version>"`.
- **Non-Shadowing Failure Handling:** If regeneration fails after an earlier `READY` report already exists, keeps completed `SummaryRecord` checkpoints intact **and avoids saving a newer `FAILED` row** that would shadow the previous `READY` report under `ReportStore.get_latest(snapshot_id)`. Only snapshots without a prior `READY` report persist `Report(status=FAILED)`.
- **Markdown Grounding & Safety:** Validates every report fact item against the verified `SummaryEvidence` pool (dropping unsupported items and recording removals under `Limitations and Uncertainties`), includes full `Analysis Coverage` counts, distinguishes static AST findings from runtime inference, and escapes raw HTML (`html.escape`) for safe downstream frontend rendering.

## Interview Questions & Answers
1. **Why avoid saving `Report(status=FAILED)` when an earlier `READY` report already exists?**
   The frozen `ReportStore.get_latest(snapshot_id)` contract returns the newest timestamped record regardless of status; writing a newer `FAILED` record would hide the valid historical `READY` report from normal retrieval.
2. **Why escape `<` and `>` inside LLM prose before rendering Markdown?**
   Treat persisted report Markdown as untrusted data so raw `<script>` or HTML injection inside repository docstrings/comments cannot execute if rendered downstream.
