# `backend/tests/integration/test_phase06_intelligence_postgres.py`

## Purpose
Real PostgreSQL 16.16 integration test suite on `codeintel_test` verifying end-to-end execution of `IntegratedAnalysisEngine`, `SnapshotAwareRetriever` (with BM25 eviction + lazy PostgreSQL rebuild), `HierarchicalSummaryService` (authoritative PostgreSQL `summaries` & `reports` tables), and `ToolCallingOrchestrator` across `v1` and `v2` snapshot isolation using deterministic fake embeddings and scripted fake LLM responses.

## Execution & Status
- Run from `backend/`: `.venv\Scripts\python.exe -m pytest tests/integration/test_phase06_intelligence_postgres.py -v`
- **Current status:** `PASSED` (1 PostgreSQL 16.16 `codeintel_test` integration test passed as part of `113 passed in 9.55s` on `2026-12-01`).
