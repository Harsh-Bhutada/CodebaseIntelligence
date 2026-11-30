# `backend/app/intelligence/baseline_rag.py`

## Purpose
Implements the frozen `Orchestrator` protocol for Phase 01 baseline RAG: verifies snapshot readiness and repository consent, retrieves bounded chunks, frames repository text as untrusted data, validates returned citations, and abstains when evidence is missing or invalid.

## Crucial Code Highlight
`_validate_and_build_answer` verifies every LLM citation against `included_chunks` (`chunk_id` membership + `chunk.start_line <= start_line <= end_line <= chunk.end_line`), drops fabricated citations with warnings, and forces `insufficient_evidence=True` if no valid citations remain.

## Security & Testing
- Enforces `SnapshotStatus.READY` (`SnapshotNotReadyError`) and `repo.allow_external_llm` (`ProviderUnavailableError`).
- Tested in `backend/tests/unit/test_baseline_rag.py`.

## Interview Questions & Answers
1. **How does the orchestrator prevent prompt injection inside analyzed repositories?**
   Snippets are wrapped in `<snippet>` data blocks and paired with a system instruction stating that repository code and comments are untrusted data, while all returned citations are validated server-side against retrieved chunk IDs and line bounds.
