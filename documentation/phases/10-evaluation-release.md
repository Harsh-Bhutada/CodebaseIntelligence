# Phase 10 — Evaluation, Hardening & Portfolio Release

## Status: VERIFIED

## Summary of Work Completed
1. **Separated Track A (Retrieval) and Track B (Answer-Generation) Evaluation Suite (`backend/tests/evaluation/`):**
   - `benchmark_dataset.py`: Immutable `eval-p10-v1` corpus (`sentinel_ledger`, 8 Python modules, 40 symbols, 36 chunks) and 42 curated evaluation queries (`36` answerable across `exact_symbol_lookup`, `natural_language_semantic`, `algorithm_explanation`, `cross_file_dependency`, `multi_hop_flow`, and `architecture_overview` + `6` `unanswerable` out-of-scope queries) with canonical source line-span ground truth.
   - `runner.py`: Reproducible CLI and programmatic runner supporting `--mode deterministic` (offline 32-D concept embedder + `DeterministicEvalLLM`), `--mode real-embedder` (`BAAI/bge-small-en-v1.5` CPU 384-D retrieval + deterministic Track B harness), and `--mode live-llm` (strictly gated by `--confirm-external-llm`, `ALLOW_EXTERNAL_LLM=true`, and `GROQ_API_KEY`). Computes deduplicated canonical span-overlap `Recall@3`, `Recall@5`, `MRR`, latency (`init_ms`, `index_ms`, `median_ms`, `p95_ms`), unanswerable diagnostics, citation validity, evidence support, abstention accuracy, tool call count, LLM call count, and token usage.
   - `test_benchmark_evaluation.py`: Automated tests enforcing span bounds, recall deduplication, cross-chunker (`SymbolAwareChunker` vs `BaselineLineChunker`) span equivalence without comparing chunk IDs, snapshot isolation, inappropriate abstention penalties, opt-out refusal on `--mode live-llm`, and secret-free JSON/Markdown generation.
2. **Security, Isolation & Release Hygiene Audit (`backend/tests/unit/test_security_and_hardening_audit.py` + Git/Dependency Audit):**
   - Verified `LocalRepositoryReader` root-boundary containment, symlink escape handling, and `.env*` / key / `.git` exclusion.
   - Verified `GitHubRepositoryReader` public HTTPS enforcement and `zip-slip` (`../`) traversal rejection.
   - Verified fail-closed global (`ALLOW_EXTERNAL_LLM=false`) and per-repo (`allow_external_llm=False`) consent gates, XML delimiter escaping (`escape_untrusted_text`), forged citation stripping (`ObservedSpanTracker`), secret redaction (`redact_secrets`), `.gitignore` protections, and clean `.env.example` templates.
   - Non-mutating Git & secret scan confirmed zero `.env`, `.pem`, `.key`, `node_modules/`, `.venv/`, or hardcoded credentials in tracked files.
3. **Portfolio Release & Interview Materials:**
   - Added [DEMO_AND_INTERVIEW_GUIDE.md](../../documentation/release/DEMO_AND_INTERVIEW_GUIDE.md) with architecture pitch, data-flow narrative, 5–10 minute live walkthrough, 8 deep technical Q&As, and honest limitations.
   - Updated [README.md](../../README.md) with empirical evaluation results, reproduction commands, demo link, and portfolio screenshot recommendations.
   - Added 1:1 mirrored documentation under `documentation/code/`.

## Measured Verification Evidence (`2026-12-02`)
- **Backend Ruff:** `.venv\Scripts\ruff.exe check app tests migrations` -> **All checks passed!**
- **Backend Mypy:** `.venv\Scripts\mypy.exe app` -> **Success: no issues found in 57 source files**
- **Backend Full Test Suite:** `.venv\Scripts\python.exe -m pytest tests -v` -> **128 passed in 32.50s** (0 failed, 0 skipped; includes PostgreSQL 16.16 `codeintel_test` integration tests, Phase 10 evaluation tests, and Phase 10 security tests)
- **Frontend Verification (`frontend/`):**
  - `npm run typecheck` -> **PASSED** (0 errors)
  - `npx vitest run` -> **6 files passed (20 passed in 7.12s)**
  - `npm run build` -> **PASSED** (`2408` modules built in `7.81s`)
- **Evaluation Benchmark (`--mode deterministic`, `eval-p10-v1`):**
  - Track A: `hybrid_rrf_rerank` MRR `0.6407` / Recall@3 `0.5750` vs `baseline_vector` MRR `0.5139` / Recall@3 `0.5079`.
  - Track B: `baseline_vector_rag` `0.8333` ans resp rate, `hybrid_rag` `0.8611`, `agentic_tool_orchestrator` `0.8611` (`avg_llm=2.29`, `avg_tools=1.29`, `citation_validity=1.0000`, `abstention_accuracy=1.0000`).
- **Evaluation Benchmark (`--mode real-embedder`, `BAAI/bge-small-en-v1.5` 384d CPU):**
  - Track A: `hybrid_rrf_noop` achieves highest Recall@3 (`0.5704`), `baseline_vector` achieves `0.5634` Recall@3 / `0.7162` Recall@5 / `0.7231` MRR, `keyword_bm25` runs at `0.40 ms` median latency.
  - Track B: `hybrid_rag` (`0.8611` resp rate, `0.5556` evid support) and `agentic_tool_orchestrator` (`0.8611` resp rate, `0.5324` evid support, `1.0000` citation validity, `1.0000` abstention accuracy) outperform `baseline_vector_rag` (`0.8056` resp rate).
- **Optional `--mode live-llm`:** **NOT RUN** (external Groq LLM intentionally kept disabled/unconfigured by default).
