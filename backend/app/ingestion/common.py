"""Shared repository ingestion filters, caps validation, hashing, and normalization helpers."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from fnmatch import fnmatch
from pathlib import PurePath, PurePosixPath

from app.contracts.models import FileCandidate
from app.core.errors import InvalidInputError

DEFAULT_ALLOWED_EXTENSIONS: tuple[str, ...] = (".py",)

EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        "dist",
        "build",
        "chroma",
        "postgres_data",
    }
)

EXCLUDED_SECRET_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.crt",
    "*.p12",
    "*.pfx",
    "*.secret",
    "id_rsa*",
    "id_ed25519*",
    ".npmrc",
    ".pypirc",
    "secrets.*",
)

LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".md": "markdown",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
}


def validate_ingestion_caps(
    *,
    max_files: int,
    max_file_bytes: int,
    max_total_bytes: int,
) -> None:
    """Validate that bounded ingestion limits are strictly positive."""
    if max_files < 1 or max_file_bytes < 1 or max_total_bytes < 1:
        raise InvalidInputError("Ingestion caps must all be positive integers.")


def normalize_allowed_extensions(allowed_extensions: Sequence[str]) -> tuple[str, ...]:
    """Normalize extension filters to lowercase dot-prefixed suffixes."""
    return tuple(
        ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        for ext in allowed_extensions
    )


def is_secret_filename(filename: str) -> bool:
    """Return True if a filename matches secret/credential file exclusion patterns."""
    lowered = filename.lower()
    return any(fnmatch(lowered, pattern) for pattern in EXCLUDED_SECRET_PATTERNS)


def has_excluded_directory_segment(rel_parts: Sequence[str]) -> bool:
    """Return True if any directory segment in a relative path is excluded."""
    return any(segment in EXCLUDED_DIRS for segment in rel_parts[:-1])


def is_allowed_extension(
    path: str | PurePath,
    allowed_extensions: tuple[str, ...],
) -> bool:
    """Return True if no extension allowlist is set or the path suffix matches."""
    if not allowed_extensions:
        return True
    suffix = (PurePosixPath(path) if isinstance(path, str) else path).suffix.lower()
    return suffix in allowed_extensions


def language_for_path(path: str | PurePath) -> str:
    """Map a file extension to a canonical lowercase language identifier."""
    suffix = (PurePosixPath(path) if isinstance(path, str) else path).suffix.lower()
    return LANGUAGE_BY_EXT.get(suffix, "text")


def decode_utf8_normalized(raw_bytes: bytes) -> str | None:
    """Decode UTF-8 bytes and normalize newlines; return None for binary or invalid UTF-8."""
    if b"\x00" in raw_bytes:
        return None
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return decoded.replace("\r\n", "\n").replace("\r", "\n")


def compute_sha256_prefixed(normalized_text: str) -> str:
    """Compute a deterministic prefixed SHA-256 content hash."""
    return f"sha256:{hashlib.sha256(normalized_text.encode('utf-8')).hexdigest()}"


def build_file_candidate(rel_posix_path: str, normalized_text: str) -> FileCandidate:
    """Build a normalized FileCandidate from validated relative POSIX path and normalized text."""
    line_count = 0 if normalized_text == "" else len(normalized_text.splitlines())
    return FileCandidate(
        path=rel_posix_path,
        content=normalized_text,
        content_hash=compute_sha256_prefixed(normalized_text),
        language=language_for_path(rel_posix_path),
        line_count=line_count,
    )
