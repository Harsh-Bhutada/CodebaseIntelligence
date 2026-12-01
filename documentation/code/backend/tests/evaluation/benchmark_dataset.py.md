# `backend/tests/evaluation/benchmark_dataset.py`

## Purpose
Defines the immutable `eval-p10-v1` synthetic repository corpus (`sentinel_ledger`, 8 Python modules covering config policy, domain exceptions, HMAC tokens, sliding-window rate limiting, double-entry ledger, transfer workflow, and redacted NDJSON audit export) alongside 42 validated queries (`36` answerable across 6 categories plus `6` unanswerable out-of-scope queries) with canonical source line-span annotations (`EvidenceSpan`, `BenchmarkQuestion`).
