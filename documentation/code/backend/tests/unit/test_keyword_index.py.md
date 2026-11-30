# `backend/tests/unit/test_keyword_index.py`

## Purpose
Unit tests verifying `tokenize_code` identifier preservation/decomposition and `InMemoryBM25KeywordIndex` hand-calculated BM25 scores, empty corpus/query handling, validation, snapshot isolation, `delete_snapshot`, and deterministic tie-breaking.
