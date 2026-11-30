# `backend/tests/unit/test_local_ingestion.py`

## Purpose
Unit tests verifying `LocalRepositoryReader` root enforcement, traversal/symlink rejection, `.git`/`.env*`/binary/secret exclusion, CRLF normalization, empty file handling, and `BudgetExceededError` caps.
