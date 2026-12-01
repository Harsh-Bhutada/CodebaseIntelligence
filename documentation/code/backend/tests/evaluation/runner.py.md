# `backend/tests/evaluation/runner.py`

## Purpose
CLI and programmatic Phase 10 evaluation runner separating **Track A** retrieval comparison (`baseline_vector`, `keyword_bm25`, `hybrid_rrf_noop`, `hybrid_rrf_rerank`, `hybrid_graph_expanded` using deduplicated span-overlap `Recall@3`, `Recall@5`, `MRR`, and latency splits) from **Track B** end-to-end answer generation (`baseline_vector_rag`, `hybrid_rag`, `agentic_tool_orchestrator` with separate answerable vs unanswerable splits, citation validity, evidence support, abstention accuracy, latency, and token/tool usage). Supports offline `--mode deterministic`, CPU neural `--mode real-embedder` (`BAAI/bge-small-en-v1.5`), and strictly consent-gated `--mode live-llm`.
