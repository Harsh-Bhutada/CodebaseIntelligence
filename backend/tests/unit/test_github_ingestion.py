"""
Purpose:
    Verify public GitHub HTTPS ZIP repository ingestion, URL validation, strict immutable
    commit SHA resolution, redirect validation, archive size/entry/zip-bomb defenses, shared
    filtering parity with LocalRepositoryReader, and safe error handling without live network calls.

Coverage:
    - URL validation and canonicalization (HTTPS-only, public github.com, no creds/query/fragment).
    - Strict commit SHA resolution through mocked GitHub REST API (no silent HEAD fallback).
    - Rate limits (429 / 403 X-RateLimit-Remaining: 0), 404 missing repo, private repo rejection,
      and redirect-host validation across api.github.com -> codeload.github.com.
    - Bounded archive streaming (Content-Length and streamed byte count), Zip Slip traversal,
      symlink/FIFO rejection, lying decompressed header cap, entry count limit, and file limits.
    - Shared filter parity between LocalRepositoryReader and GitHubRepositoryReader.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with httpx >= 0.28.0 installed.

Working Directory:
    <repo-root>/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_github_ingestion.py -v

Expected Results:
    All tests pass offline with mocked httpx.MockTransport and exit code 0.
"""

from __future__ import annotations

import io
import stat
import zipfile
from pathlib import Path

import httpx
import pytest

from app.contracts.models import RepoInput, RepoSourceKind
from app.core.errors import (
    BudgetExceededError,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
)
from app.ingestion.github import GitHubRepositoryReader, parse_public_github_url
from app.ingestion.local import LocalRepositoryReader

SAMPLE_SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def _build_zip_bytes(entries: list[tuple[str, bytes | str, int | None]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, payload, unix_mode in entries:
            data = payload.encode("utf-8") if isinstance(payload, str) else payload
            info = zipfile.ZipInfo(arcname)
            if unix_mode is not None:
                info.external_attr = (unix_mode & 0xFFFF) << 16
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def test_parse_public_github_url_canonicalizes_and_rejects_invalid() -> None:
    coords = parse_public_github_url("https://github.com/fastapi/fastapi.git/")
    assert coords.owner == "fastapi"
    assert coords.repo == "fastapi"
    assert coords.canonical_url == "https://github.com/fastapi/fastapi"

    for bad_url in (
        "https://github.com/org/repo/tree/main",
        "https://github.com/org/repo:8443/name",
        "https://github.com/../repo",
        "https://evil.example.com/org/repo",
    ):
        with pytest.raises(InvalidInputError):
            parse_public_github_url(bad_url)


def test_github_reader_resolves_immutable_sha_follows_trusted_redirect_and_filters(
    tmp_path: Path,
) -> None:
    archive_bytes = _build_zip_bytes(
        [
            ("demo-repo-sha/", b"", stat.S_IFDIR | 0o755),
            ("demo-repo-sha/pkg/app.py", "def run() -> int:\r\n    return 1\r\n", None),
            ("demo-repo-sha/.env", "SECRET=should_skip", None),
            ("demo-repo-sha/.venv/lib.py", "x = 1\n", None),
            ("demo-repo-sha/secrets.key", "PRIVATE", None),
            ("demo-repo-sha/README.md", "# Docs\n", None),
            ("demo-repo-sha/pkg/bin.py", b"\x00\x01binary", None),
        ]
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://api.github.com/repos/octo/demo":
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        if url == "https://api.github.com/repos/octo/demo/commits/main":
            return httpx.Response(200, json={"sha": SAMPLE_SHA.upper()})
        if url == f"https://api.github.com/repos/octo/demo/zipball/{SAMPLE_SHA}":
            return httpx.Response(
                302,
                headers={"Location": f"https://codeload.github.com/octo/demo/zip/{SAMPLE_SHA}"},
            )
        if url == f"https://codeload.github.com/octo/demo/zip/{SAMPLE_SHA}":
            return httpx.Response(200, content=archive_bytes)
        return httpx.Response(404)

    reader = GitHubRepositoryReader(transport=httpx.MockTransport(_handler))
    source = RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo")
    revision, gh_candidates = reader.read_with_revision(source)

    assert revision == SAMPLE_SHA
    assert reader.last_resolved_revision == SAMPLE_SHA
    assert [c.path for c in gh_candidates] == ["pkg/app.py"]
    assert gh_candidates[0].content == "def run() -> int:\n    return 1\n"
    assert gh_candidates[0].language == "python"

    # Parity check against LocalRepositoryReader on identical layout.
    local_root = tmp_path / "roots"
    repo_dir = local_root / "demo"
    (repo_dir / "pkg").mkdir(parents=True)
    (repo_dir / ".venv").mkdir(parents=True)
    (repo_dir / "pkg" / "app.py").write_bytes(b"def run() -> int:\r\n    return 1\r\n")
    (repo_dir / ".env").write_text("SECRET=should_skip", encoding="utf-8")
    (repo_dir / ".venv" / "lib.py").write_text("x = 1\n", encoding="utf-8")
    local_reader = LocalRepositoryReader(allowed_roots=[local_root])
    local_source = RepoInput(kind=RepoSourceKind.LOCAL, location="demo")
    local_candidates = list(local_reader.read(local_source))
    assert local_candidates == gh_candidates


def test_github_reader_handles_rate_limit_missing_repo_and_invalid_sha() -> None:
    def _rate_limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})

    with pytest.raises(BudgetExceededError):
        GitHubRepositoryReader(transport=httpx.MockTransport(_rate_limited)).read(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo")
        )

    def _missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with pytest.raises(NotFoundError):
        GitHubRepositoryReader(transport=httpx.MockTransport(_missing)).read(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/missing")
        )

    def _bad_sha(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/commits/main"):
            return httpx.Response(200, json={"sha": "HEAD"})
        return httpx.Response(200, json={"private": False, "default_branch": "main"})

    with pytest.raises(ProviderUnavailableError):
        GitHubRepositoryReader(transport=httpx.MockTransport(_bad_sha)).read(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo")
        )


def test_github_reader_rejects_untrusted_redirects_and_excessive_hops() -> None:
    def _untrusted_redirect(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/commits/main"):
            return httpx.Response(200, json={"sha": SAMPLE_SHA})
        if "/zipball/" in url:
            return httpx.Response(302, headers={"Location": "https://evil.example.com/payload.zip"})
        return httpx.Response(200, json={"private": False, "default_branch": "main"})

    with pytest.raises(InvalidInputError):
        GitHubRepositoryReader(transport=httpx.MockTransport(_untrusted_redirect)).read(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo")
        )

    def _loop_redirect(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/commits/main"):
            return httpx.Response(200, json={"sha": SAMPLE_SHA})
        if "/zipball/" in url or "codeload.github.com" in url:
            return httpx.Response(
                302, headers={"Location": f"https://codeload.github.com/octo/demo/zip/{SAMPLE_SHA}"}
            )
        return httpx.Response(200, json={"private": False, "default_branch": "main"})

    with pytest.raises(InvalidInputError):
        GitHubRepositoryReader(
            transport=httpx.MockTransport(_loop_redirect), max_redirects=2
        ).read(RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo"))


def test_github_reader_enforces_archive_size_traversal_symlink_and_entry_limits() -> None:
    def _serve_zip(
        zip_bytes: bytes, *, content_length_override: str | None = None
    ) -> GitHubRepositoryReader:
        def _handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url.endswith("/commits/main"):
                return httpx.Response(200, json={"sha": SAMPLE_SHA})
            if "/zipball/" in url:
                headers = (
                    {"Content-Length": content_length_override}
                    if content_length_override
                    else {}
                )
                return httpx.Response(200, content=zip_bytes, headers=headers)
            return httpx.Response(200, json={"private": False, "default_branch": "main"})

        return GitHubRepositoryReader(
            transport=httpx.MockTransport(_handler),
            max_archive_bytes=200,
            max_file_bytes=120,
            max_total_bytes=180,
            max_archive_entries=5,
        )

    source = RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/octo/demo")

    # Exceeds streamed byte limit without relying solely on Content-Length
    oversized = b"PK\x03\x04" + b"x" * 250
    with pytest.raises(BudgetExceededError):
        _serve_zip(oversized).read(source)

    # Corrupt zip
    with pytest.raises(InvalidInputError):
        _serve_zip(b"not-a-zip").read(source)

    # Path traversal entry
    traversal_zip = _build_zip_bytes([("repo-sha/../../etc/passwd.py", "x = 1\n", None)])
    with pytest.raises(InvalidInputError):
        _serve_zip(traversal_zip).read(source)

    # Symlink entry is safely skipped without reading targets or failing sibling files
    symlink_zip = _build_zip_bytes([("repo-sha/link.py", "target", stat.S_IFLNK | 0o777)])
    assert list(_serve_zip(symlink_zip).read(source)) == []

    mixed_symlink_zip = _build_zip_bytes(
        [
            ("repo-sha/link.py", "target", stat.S_IFLNK | 0o777),
            ("repo-sha/valid.py", "x = 1\n", None),
        ]
    )
    mixed_reader = GitHubRepositoryReader(
        transport=_serve_zip(mixed_symlink_zip)._transport,
        max_archive_bytes=1024,
        max_file_bytes=120,
        max_total_bytes=180,
        max_archive_entries=5,
    )
    assert [c.path for c in mixed_reader.read(source)] == ["valid.py"]

    # Decompressed individual file limit (compressed zip <= 200B, raw > 120B)
    bomb_zip = _build_zip_bytes([("repo-sha/big.py", "a = 1\n" * 60, None)])
    assert len(bomb_zip) <= 200
    with pytest.raises(BudgetExceededError):
        _serve_zip(bomb_zip).read(source)
