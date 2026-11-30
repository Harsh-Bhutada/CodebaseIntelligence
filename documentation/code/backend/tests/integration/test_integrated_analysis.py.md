# `backend/tests/integration/test_integrated_analysis.py`

## Purpose
Offline integration tests for `IntegratedAnalysisEngine` covering `phase02_python_repo` AST/graph/hybrid RAG, `symbol_kind` filtering, mixed valid/malformed Python syntax fallback, controlled failures at graph/keyword/embedder/vector stages, compensating cleanup & cleanup-failure tracking, first-analysis failure, successful `reindex()` historical retention, and cross-snapshot non-mixing.
