"""Bounded public GitHub HTTPS ZIP archive repository reader implementing RepositoryReader."""

from __future__ import annotations

import re
import stat
import tempfile
import time
import zipfile
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote, urlparse

import httpx

from app.contracts.models import FileCandidate, RepoInput, RepoSourceKind
from app.core.errors import (
    BudgetExceededError,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
    redact_secrets,
)
from app.ingestion.common import (
    DEFAULT_ALLOWED_EXTENSIONS,
    build_file_candidate,
    decode_utf8_normalized,
    has_excluded_directory_segment,
    is_allowed_extension,
    is_secret_filename,
    normalize_allowed_extensions,
    validate_ingestion_caps,
)

GITHUB_API_BASE_URL = "https://api.github.com"
ALLOWED_GITHUB_HOSTS: frozenset[str] = frozenset(
    {"github.com", "api.github.com", "codeload.github.com"}
)
_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_DOWNLOAD_CHUNK_BYTES = 65_536
_SPOOLED_MEMORY_THRESHOLD_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class GitHubRepoCoordinates:
    """Validated public GitHub owner, repository name, and canonical HTTPS URL."""

    owner: str
    repo: str

    @property
    def canonical_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"


def parse_public_github_url(location: str) -> GitHubRepoCoordinates:
    """Validate and canonicalize a public https://github.com/<owner>/<repo> URL."""
    raw = location.strip()
    if not raw or "\x00" in raw:
        raise InvalidInputError("GitHub repository URL must be non-empty.")

    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() != "github.com":
        raise InvalidInputError(
            "Only public https://github.com/<owner>/<repo> URLs are supported."
        )
    if parsed.port is not None and parsed.port != 443:
        raise InvalidInputError("Non-standard ports are not allowed for GitHub URLs.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise InvalidInputError("GitHub URL must not contain credentials, queries, or fragments.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) != 2:
        raise InvalidInputError(
            "GitHub URL must identify exactly owner and repository name."
        )

    owner = segments[0]
    repo = segments[1][:-4] if segments[1].endswith(".git") else segments[1]
    if (
        owner in {".", ".."}
        or repo in {"", ".", ".."}
        or not _SLUG_RE.match(owner)
        or not _SLUG_RE.match(repo)
    ):
        raise InvalidInputError("Invalid GitHub owner or repository name.")

    return GitHubRepoCoordinates(owner=owner, repo=repo)


def _validate_trusted_https_url(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in ALLOWED_GITHUB_HOSTS:
        raise InvalidInputError(
            "Redirect or target URL points outside allowed GitHub hosts.",
            details={"host": host or "<empty>"},
        )
    if parsed.port is not None and parsed.port != 443:
        raise InvalidInputError("Unexpected non-HTTPS port in GitHub endpoint URL.")
    if parsed.username or parsed.password:
        raise InvalidInputError("Embedded URL credentials are forbidden.")


def _validate_archive_entry_path(raw_name: str) -> list[str]:
    """Validate a raw ZIP entry path against traversal, absolute paths, and ambiguities."""
    if not raw_name or "\x00" in raw_name or "\\" in raw_name:
        raise InvalidInputError(
            "GitHub archive contains an unsafe entry path.",
            details={"entry": raw_name},
        )
    has_drive_prefix = (
        len(raw_name) >= 2 and raw_name[1] == ":" and raw_name[0].isalpha()
    )
    if raw_name.startswith("/") or has_drive_prefix:
        raise InvalidInputError(
            "GitHub archive contains an absolute or drive-prefixed entry path.",
            details={"entry": raw_name},
        )
    parts = [part for part in raw_name.rstrip("/").split("/") if part]
    if not parts or any(part in {".", ".."} for part in raw_name.split("/") if part):
        raise InvalidInputError(
            "GitHub archive contains path traversal or empty path segments.",
            details={"entry": raw_name},
        )
    return parts


class GitHubRepositoryReader:
    """Bounded public GitHub reader resolving immutable commit SHAs and streaming ZIP archives."""

    def __init__(
        self,
        *,
        allowed_extensions: Sequence[str] = DEFAULT_ALLOWED_EXTENSIONS,
        max_files: int = 2000,
        max_file_bytes: int = 524_288,
        max_total_bytes: int = 52_428_800,
        max_archive_bytes: int = 52_428_800,
        max_archive_entries: int = 10_000,
        request_timeout_seconds: int = 60,
        max_redirects: int = 5,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        validate_ingestion_caps(
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            max_total_bytes=max_total_bytes,
        )
        if max_archive_bytes < 1 or max_archive_entries < 1:
            raise InvalidInputError("Archive caps must be positive integers.")
        if request_timeout_seconds < 1:
            raise InvalidInputError("request_timeout_seconds must be >= 1.")
        if max_redirects < 0:
            raise InvalidInputError("max_redirects must be >= 0.")

        self._allowed_extensions = normalize_allowed_extensions(allowed_extensions)
        self._max_files = max_files
        self._max_file_bytes = max_file_bytes
        self._max_total_bytes = max_total_bytes
        self._max_archive_bytes = max_archive_bytes
        self._max_archive_entries = max_archive_entries
        self._request_timeout_seconds = request_timeout_seconds
        self._max_redirects = max_redirects
        self._transport = transport
        self._last_resolved_revision: str | None = None

    @property
    def last_resolved_revision(self) -> str | None:
        """Return the most recently resolved immutable commit SHA (if any)."""
        return self._last_resolved_revision

    def read(self, source: RepoInput) -> Iterable[FileCandidate]:
        """Validate GitHub source, resolve commit SHA, and return bounded FileCandidates."""
        _revision, candidates = self.read_with_revision(source)
        return candidates

    def read_with_revision(self, source: RepoInput) -> tuple[str, list[FileCandidate]]:
        """Resolve immutable GitHub commit SHA and extract bounded, filtered FileCandidates."""
        if source.kind != RepoSourceKind.GITHUB:
            raise InvalidInputError(
                "GitHubRepositoryReader only accepts RepoSourceKind.GITHUB sources.",
                details={"kind": source.kind.value},
            )

        coords = parse_public_github_url(source.location)
        deadline = time.monotonic() + float(self._request_timeout_seconds)

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "CodebaseIntelligencePlatform/0.1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        client_kwargs: dict[str, object] = {
            "timeout": float(self._request_timeout_seconds),
            "headers": headers,
            "follow_redirects": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        with httpx.Client(**client_kwargs) as client:  # type: ignore[arg-type]
            commit_sha = self._resolve_immutable_commit_sha(client, coords, deadline)
            zip_url = (
                f"{GITHUB_API_BASE_URL}/repos/{quote(coords.owner, safe='')}/"
                f"{quote(coords.repo, safe='')}/zipball/{commit_sha}"
            )
            self._last_resolved_revision = commit_sha

            with tempfile.SpooledTemporaryFile(
                max_size=_SPOOLED_MEMORY_THRESHOLD_BYTES, mode="w+b"
            ) as tmp_archive:
                self._download_archive_bounded(client, zip_url, tmp_archive, deadline)
                tmp_archive.seek(0)
                candidates = self._read_zip_candidates(tmp_archive)

        return commit_sha, candidates

    def _check_deadline(self, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            raise ProviderUnavailableError(
                "GitHub request exceeded configured total duration limit."
            )
        return remaining

    def _handle_error_response(self, response: httpx.Response, *, context: str) -> None:
        status = response.status_code
        if status == 404:
            raise NotFoundError(
                f"Public GitHub {context} was not found.",
                details={"status_code": status},
            )
        remaining_hdr = response.headers.get("X-RateLimit-Remaining", "")
        if status == 429 or (status == 403 and remaining_hdr == "0"):
            raise BudgetExceededError(
                "GitHub API rate limit exceeded; retry after reset window.",
                details={"status_code": status},
            )
        if status == 403:
            raise InvalidInputError(
                f"GitHub {context} access was denied (private or restricted repository).",
                details={"status_code": status},
            )
        if status >= 400:
            raise ProviderUnavailableError(
                f"GitHub {context} request failed with HTTP {status}.",
                details={"status_code": status},
            )

    def _get_with_validated_redirects(
        self,
        client: httpx.Client,
        initial_url: str,
        deadline: float,
    ) -> httpx.Response:
        current_url = initial_url
        for _hop in range(self._max_redirects + 1):
            _validate_trusted_https_url(current_url)
            remaining = self._check_deadline(deadline)
            try:
                response = client.get(current_url, timeout=remaining)
            except httpx.TimeoutException as exc:
                raise ProviderUnavailableError("GitHub API request timed out.") from exc
            except httpx.RequestError as exc:
                raise ProviderUnavailableError(
                    f"Network error contacting GitHub: {redact_secrets(str(exc))}"
                ) from exc

            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location", "").strip()
                if not location:
                    raise ProviderUnavailableError("GitHub returned a redirect without Location.")
                resolved = str(response.url.join(location))
                _validate_trusted_https_url(resolved)
                current_url = resolved
                continue
            return response

        raise InvalidInputError(
            "GitHub redirect count exceeded allowed maximum.",
            details={"max_redirects": self._max_redirects},
        )

    def _resolve_immutable_commit_sha(
        self,
        client: httpx.Client,
        coords: GitHubRepoCoordinates,
        deadline: float,
    ) -> str:
        repo_url = (
            f"{GITHUB_API_BASE_URL}/repos/{quote(coords.owner, safe='')}/"
            f"{quote(coords.repo, safe='')}"
        )
        repo_resp = self._get_with_validated_redirects(client, repo_url, deadline)
        self._handle_error_response(repo_resp, context="repository")

        try:
            repo_payload = repo_resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError("Invalid JSON in GitHub repository metadata.") from exc

        if not isinstance(repo_payload, dict):
            raise ProviderUnavailableError("Unexpected GitHub repository metadata shape.")
        if bool(repo_payload.get("private", False)):
            raise InvalidInputError("Private GitHub repositories are not supported.")

        default_branch = str(repo_payload.get("default_branch", "")).strip()
        if not default_branch:
            raise ProviderUnavailableError("GitHub repository metadata missing default_branch.")

        commit_url = (
            f"{repo_url}/commits/{quote(default_branch, safe='')}"
        )
        commit_resp = self._get_with_validated_redirects(client, commit_url, deadline)
        self._handle_error_response(commit_resp, context="commit revision")

        try:
            commit_payload = commit_resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError("Invalid JSON in GitHub commit metadata.") from exc

        sha = str(commit_payload.get("sha", "")).strip() if isinstance(commit_payload, dict) else ""
        if not _SHA_RE.match(sha):
            raise ProviderUnavailableError(
                "GitHub commit API did not return a valid immutable SHA-1 commit hash."
            )
        return sha.lower()

    def _download_archive_bounded(
        self,
        client: httpx.Client,
        initial_url: str,
        target_file: tempfile.SpooledTemporaryFile[bytes],
        deadline: float,
    ) -> None:
        current_url = initial_url
        for _hop in range(self._max_redirects + 1):
            _validate_trusted_https_url(current_url)
            remaining = self._check_deadline(deadline)
            try:
                with client.stream("GET", current_url, timeout=remaining) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location", "").strip()
                        if not location:
                            raise ProviderUnavailableError(
                                "GitHub archive redirect missing Location header."
                            )
                        resolved = str(response.url.join(location))
                        _validate_trusted_https_url(resolved)
                        current_url = resolved
                        continue

                    self._handle_error_response(response, context="archive")

                    content_length_raw = response.headers.get("Content-Length", "").strip()
                    if (
                        content_length_raw.isdigit()
                        and int(content_length_raw) > self._max_archive_bytes
                    ):
                        raise BudgetExceededError(
                            "GitHub archive Content-Length exceeds max_archive_bytes.",
                            details={"max_archive_bytes": self._max_archive_bytes},
                        )

                    downloaded_bytes = 0
                    for chunk in response.iter_bytes(chunk_size=_DOWNLOAD_CHUNK_BYTES):
                        self._check_deadline(deadline)
                        downloaded_bytes += len(chunk)
                        if downloaded_bytes > self._max_archive_bytes:
                            raise BudgetExceededError(
                                "GitHub archive download exceeds max_archive_bytes.",
                                details={"max_archive_bytes": self._max_archive_bytes},
                            )
                        target_file.write(chunk)
                    return
            except httpx.TimeoutException as exc:
                raise ProviderUnavailableError("GitHub archive download timed out.") from exc
            except httpx.RequestError as exc:
                raise ProviderUnavailableError(
                    f"Network error downloading GitHub archive: {redact_secrets(str(exc))}"
                ) from exc

        raise InvalidInputError(
            "GitHub archive redirect count exceeded allowed maximum.",
            details={"max_redirects": self._max_redirects},
        )

    def _read_zip_candidates(
        self, archive_stream: tempfile.SpooledTemporaryFile[bytes]
    ) -> list[FileCandidate]:
        try:
            zf = zipfile.ZipFile(archive_stream, mode="r")
        except (zipfile.BadZipFile, OSError) as exc:
            raise InvalidInputError("Downloaded GitHub archive is not a valid ZIP file.") from exc

        candidates: list[FileCandidate] = []
        seen_paths: set[str] = set()
        root_prefix: str | None = None
        total_decompressed_bytes = 0
        total_kept_bytes = 0

        with zf:
            infos = zf.infolist()
            if len(infos) > self._max_archive_entries:
                raise BudgetExceededError(
                    "GitHub archive entry count exceeds max_archive_entries limit.",
                    details={"max_archive_entries": self._max_archive_entries},
                )

            for info in infos:
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise InvalidInputError(
                        "Symlinks inside GitHub archives are forbidden.",
                        details={"entry": info.filename},
                    )
                if mode and (
                    stat.S_ISBLK(mode)
                    or stat.S_ISCHR(mode)
                    or stat.S_ISFIFO(mode)
                    or stat.S_ISSOCK(mode)
                ):
                    raise InvalidInputError(
                        "Special filesystem entries inside GitHub archives are forbidden.",
                        details={"entry": info.filename},
                    )

                parts = _validate_archive_entry_path(info.filename)
                if root_prefix is None and (info.is_dir() or len(parts) > 1):
                    root_prefix = parts[0]

                if info.is_dir():
                    if len(parts) == 1 and parts[0] != root_prefix:
                        raise InvalidInputError(
                            "GitHub archive contains unexpected multiple root directories.",
                            details={"entry": info.filename},
                        )
                    continue

                if root_prefix is None or len(parts) < 2 or parts[0] != root_prefix:
                    raise InvalidInputError(
                        "GitHub archive entry is missing expected single repository root prefix.",
                        details={"entry": info.filename},
                    )

                rel_parts = parts[1:]
                rel_posix = "/".join(rel_parts)
                if rel_posix in seen_paths:
                    raise InvalidInputError(
                        "GitHub archive contains duplicate normalized file path.",
                        details={"path": rel_posix},
                    )
                seen_paths.add(rel_posix)

                if has_excluded_directory_segment(rel_parts):
                    continue

                filename = rel_parts[-1]
                if is_secret_filename(filename):
                    continue

                if not is_allowed_extension(rel_posix, self._allowed_extensions):
                    continue

                if info.file_size > self._max_file_bytes:
                    raise BudgetExceededError(
                        "Source file exceeds max_file_bytes limit.",
                        details={
                            "path": rel_posix,
                            "bytes": info.file_size,
                            "max_file_bytes": self._max_file_bytes,
                        },
                    )

                raw_bytes = self._read_bounded_entry_bytes(zf, info, rel_posix)
                byte_len = len(raw_bytes)
                total_decompressed_bytes += byte_len
                if total_decompressed_bytes > self._max_total_bytes:
                    raise BudgetExceededError(
                        "Decompressed repository archive exceeds max_total_bytes limit.",
                        details={"max_total_bytes": self._max_total_bytes},
                    )

                if b"\x00" in raw_bytes:
                    continue

                if len(candidates) + 1 > self._max_files:
                    raise BudgetExceededError(
                        "Repository exceeds max_files limit.",
                        details={"max_files": self._max_files},
                    )

                total_kept_bytes += byte_len
                if total_kept_bytes > self._max_total_bytes:
                    raise BudgetExceededError(
                        "Repository exceeds max_total_bytes limit.",
                        details={"max_total_bytes": self._max_total_bytes},
                    )

                normalized = decode_utf8_normalized(raw_bytes)
                if normalized is None:
                    continue

                candidates.append(build_file_candidate(rel_posix, normalized))

        candidates.sort(key=lambda c: PurePosixPath(c.path).as_posix())
        return candidates

    def _read_bounded_entry_bytes(
        self, zf: zipfile.ZipFile, info: zipfile.ZipInfo, rel_posix: str
    ) -> bytes:
        try:
            with zf.open(info, mode="r") as member:
                data = member.read(self._max_file_bytes + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, OSError) as exc:
            raise InvalidInputError(
                "GitHub archive contains a corrupt or unsupported compressed entry.",
                details={"path": rel_posix},
            ) from exc

        if len(data) > self._max_file_bytes:
            raise BudgetExceededError(
                "Decompressed source file exceeds max_file_bytes limit.",
                details={"path": rel_posix, "max_file_bytes": self._max_file_bytes},
            )
        return data
