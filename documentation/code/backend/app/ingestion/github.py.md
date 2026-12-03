# `backend/app/ingestion/github.py`

## Purpose
Implements the frozen `RepositoryReader` protocol for public `https://github.com/<owner>/<repo>` repositories via bounded HTTPS `httpx` ZIP archive streaming, strict immutable commit SHA resolution, and in-stream archive validation—without invoking external `git` binaries or executing repository code.

## Classes & Functions
- `GitHubRepoCoordinates`: frozen dataclass (`owner`, `repo`, `canonical_url`).
- `parse_public_github_url(location) -> GitHubRepoCoordinates`: validates HTTPS scheme, `github.com` host, port `443`/none, absence of credentials/queries/fragments, exact `owner/repo` shape (stripping optional `.git`), and slug safety.
- `_validate_trusted_https_url(url)`: SSRF allowlist enforcing HTTPS + host in `{"github.com", "api.github.com", "codeload.github.com"}` before every request and redirect hop.
- `_validate_archive_entry_path(raw_name)`: rejects NUL bytes, backslashes (`\`), leading `/`, Windows drive letters, `.`, `..`, and empty segments.
- `GitHubRepositoryReader`:
  - `read(source)` / `read_with_revision(source) -> tuple[str, list[FileCandidate]]`.
  - `_resolve_immutable_commit_sha`: calls `https://api.github.com/repos/{owner}/{repo}` (rejects private repos) and `/commits/{default_branch}`, validating a 40-char hex SHA-1 hash with **no fallback to mutable `HEAD`**.
  - `_get_with_validated_redirects` & `_download_archive_bounded`: follow up to `max_redirects` (default `5`), validate every redirect target host/scheme, enforce cumulative deadline (`request_timeout_seconds`), reject oversized `Content-Length`, and count actual streamed bytes into a `SpooledTemporaryFile` (auto-cleaned on exit/failure) up to `max_archive_bytes`.
  - `_read_zip_candidates` & `_read_bounded_entry_bytes`: check total archive entry cap (`max_archive_entries`), safely skip symlink entries (`stat.S_ISLNK`) without reading targets while rejecting special filesystem files, strip the single repository top-level prefix, reject duplicate paths, read at most `max_file_bytes + 1` bytes per member to defeat lying ZIP headers, cap cumulative decompressed bytes, apply shared `ingestion/common.py` filters, and sort candidates by POSIX path.

## Security, Complexity & Limitations
- Time complexity: $O(A + F \log F)$ for streaming download size $A$ and sorting $F$ kept files; space bounded by `SpooledTemporaryFile` threshold + `max_total_bytes`.
- **Known limitations:** GitHub ZIP archives do not include `.git` commit history, Git submodules (rendered as empty directories/entries), or Git LFS pointer targets. Unauthenticated GitHub REST API calls are subject to GitHub's IP rate limits (`403` / `429` handled via `BudgetExceededError`).
- Tested offline via mocked HTTP transports in `backend/tests/unit/test_github_ingestion.py`.

## Interview Questions & Answers
1. **Why disable `httpx` automatic redirects (`follow_redirects=False`)?**
   Automatic redirects could follow an `api.github.com` response to an untrusted host or HTTP downgrade before application inspection; manual hop validation verifies HTTPS and `ALLOWED_GITHUB_HOSTS` before every hop.
2. **How is a ZIP bomb with forged uncompressed headers blocked?**
   `_read_bounded_entry_bytes` reads chunks up to `max_file_bytes + 1` directly from the decompression stream and enforces cumulative decompressed bytes (`max_total_bytes`) regardless of `ZipInfo.file_size`.
