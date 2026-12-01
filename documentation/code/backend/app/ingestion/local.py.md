# `backend/app/ingestion/local.py`

## Purpose
Implements the frozen `RepositoryReader` protocol for bounded, deterministic, safe ingestion of local Python repositories within explicitly configured approved root directories. Delegates shared filtering, UTF-8 decoding, SHA-256 hashing, and language mapping helpers to `app/ingestion/common.py`.

## Classes & Functions
- Re-exports `EXCLUDED_DIRS`, `EXCLUDED_SECRET_PATTERNS`, `DEFAULT_ALLOWED_EXTENSIONS`, `_is_secret_filename`, and `_language_for_path` from `app.ingestion.common` for backward compatibility.
- `LocalRepositoryReader`:
  - `__init__(allowed_roots, allowed_extensions=(".py",), max_files=2000, max_file_bytes=524_288, max_total_bytes=52_428_800)`: Canonicalizes approved roots via `.resolve(strict=True)`.
  - `_resolve_repo_root(location: str) -> Path`: Rejects empty strings, `..` traversal, symlinks along paths, and escapes outside approved roots.
  - `_contains_symlink(root: Path, rel_path: Path) -> bool`: Walks each relative path component checking `is_symlink()` before resolution.
  - `read(source: RepoInput) -> Iterable[FileCandidate]`: Uses `os.walk(..., followlinks=False)` with sorted directory/file names, skips symlinks/excluded dirs/secret files/binary null-byte files/non-UTF-8 files, enforces `max_file_bytes`/`max_files`/`max_total_bytes` via `BudgetExceededError`, normalizes CRLF -> LF, and computes SHA-256 `content_hash`.

## Security & Complexity
- Never executes repository code or follows symlinks.
- Complexity: $O(F + B)$ where $F$ is visited files and $B$ is total scanned bytes (bounded by `max_files` and `max_total_bytes`).
- Tested in `backend/tests/unit/test_local_ingestion.py`.

## Interview Questions & Answers
1. **Why check `_contains_symlink` component-by-component instead of only calling `Path.resolve()`?**
   `resolve()` follows symlinks silently before `is_relative_to()` runs; checking each path segment beforehand rejects symlinked directories or files explicitly.
2. **Why normalize `\r\n` to `\n` before hashing?**
   Cross-platform line-ending consistency ensures identical `content_hash` and `line_count` values across Windows and Linux checkouts.
