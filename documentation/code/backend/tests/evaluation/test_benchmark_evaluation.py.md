# `backend/tests/evaluation/test_benchmark_evaluation.py`

## Purpose
Automated unit/evaluation tests validating `eval-p10-v1` dataset bounds, deduplicated span-overlap `Recall@K` and `MRR`, cross-chunker span equivalence (`SymbolAwareChunker` vs `BaselineLineChunker`), end-to-end deterministic Track A & Track B execution, abstention/citation penalties, snapshot isolation, strict `--mode live-llm` refusal without opt-in flags, and secret-free JSON/Markdown report generation.
