# `backend/app/ingestion/common.py`

## Purpose
Centralizes shared repository ingestion filtering rules, boundary cap validation, UTF-8 text normalization, SHA-256 content hashing, and file language detection so `LocalRepositoryReader` and `GitHubRepositoryReader` enforce identical security and quality policies without code duplication.

## Constants & Functions
- `DEFAULT_ALLOWED_EXTENSIONS`: `(".py",)`.
- `EXCLUDED_DIRS`: `frozenset` containing `.git`, `.hg`, `.svn`, `.venv`, `venv`, `env`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `dist`, `build`, `chroma`, `postgres_data`.
- `EXCLUDED_SECRET_PATTERNS`: filename patterns for `.env`, `.env.*`, private keys, certificates, SSH keys, `.npmrc`, `.pypirc`, and `secrets.*`.
- `LANGUAGE_BY_EXT`: maps normalized lowercase file suffixes to language identifiers.
- `validate_ingestion_caps(max_files, max_file_bytes, max_total_bytes)`: ensures all configured bounds are strictly positive (`InvalidInputError`).
- `normalize_allowed_extensions(allowed_extensions) -> tuple[str, ...]`: lowercases and dot-prefixes extensions.
- `is_secret_filename(filename) -> bool`: case-insensitive `fnmatch` check against `EXCLUDED_SECRET_PATTERNS`.
- `has_excluded_directory_segment(rel_parts) -> bool`: checks parent segments against `EXCLUDED_DIRS`.
- `is_allowed_extension(path, allowed_extensions) -> bool`: filters by suffix allowlist.
- `language_for_path(path) -> str`: resolves language identifier (fallback `"text"`).
- `decode_utf8_normalized(raw_bytes) -> str | None`: rejects NUL-byte binaries and invalid UTF-8 cleanly; normalizes CRLF/CR to `\n`.
- `compute_sha256_prefixed(normalized_text) -> str` and `build_file_candidate(rel_posix_path, normalized_text) -> FileCandidate`.

## Security, Limitations & Complexity
- Time complexity is $O(B)$ in file byte size for UTF-8 decoding and SHA-256 hashing.
- Filename-pattern filtering does not inspect arbitrary file contents for secrets; untrusted source text must still avoid raw logging and execution.
- Tested via `tests/unit/test_local_ingestion.py` and `tests/unit/test_github_ingestion.py`.

## Interview Questions & Answers
1. **Why extract a shared `ingestion/common.py` instead of inheriting `GitHubRepositoryReader` from `LocalRepositoryReader`?**
   Local filesystem walks and ZIP archive streams differ structurally; sharing pure filtering and normalization functions avoids coupling `LocalRepositoryReader` root checks to archive handling while guaranteeing identical security filters.
2. **Why reject NUL bytes before UTF-8 decoding?**
   UTF-8 allows `\x00` bytes; checking `b"\x00" in raw_bytes` ensures binary blobs misnamed `.py` are never persisted into source tables or chunk indexes.
