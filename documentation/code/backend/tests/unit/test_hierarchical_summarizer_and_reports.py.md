# `backend/tests/unit/test_hierarchical_summarizer_and_reports.py`

## Purpose
Offline unit tests verifying bottom-up `FILE` -> `MODULE` -> `REPOSITORY` summarization, canonical `.` root-module scope, verified evidence preservation, fabricated report citation/claim stripping, partial coverage disclosures, HTML escaping, `model@version` caching/invalidation, checkpoint reuse on retry, non-destructive preservation of prior `READY` reports on failed regeneration, cumulative call/token caps, per-snapshot duplicate lock protection, and double consent enforcement.

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/unit/test_hierarchical_summarizer_and_reports.py -v`
- **Current status:** `PASSED` (3 tests passed as part of `113 passed in 9.55s` on `2026-12-01`).
