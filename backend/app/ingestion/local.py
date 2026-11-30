"""Bounded local repository reader implementing the frozen RepositoryReader protocol."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Sequence
from fnmatch import fnmatch
from pathlib import Path

from app.contracts.models import FileCandidate, RepoInput, RepoSourceKind
from app.core.errors import BudgetExceededError, InvalidInputError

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

_LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".md": "markdown",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
}


def _is_secret_filename(filename: str) -> bool:
    lowered = filename.lower()
    return any(fnmatch(lowered, pattern) for pattern in EXCLUDED_SECRET_PATTERNS)


def _language_for_path(path: Path) -> str:
    return _LANGUAGE_BY_EXT.get(path.suffix.lower(), "text")


class LocalRepositoryReader:
    """Safely enumerates bounded UTF-8 text files under approved local roots."""

    def __init__(
        self,
        allowed_roots: Sequence[str | Path],
        *,
        allowed_extensions: Sequence[str] = DEFAULT_ALLOWED_EXTENSIONS,
        max_files: int = 2000,
        max_file_bytes: int = 524_288,
        max_total_bytes: int = 52_428_800,
    ) -> None:
        if max_files < 1 or max_file_bytes < 1 or max_total_bytes < 1:
            raise InvalidInputError("Ingestion caps must all be positive integers.")

        resolved_roots: list[Path] = []
        for raw_root in allowed_roots:
            root_str = str(raw_root).strip()
            if not root_str:
                continue
            root_path = Path(root_str)
            if not root_path.exists() or not root_path.is_dir():
                raise InvalidInputError(
                    "Configured allowed local root does not exist.",
                    details={"root": root_str},
                )
            resolved_roots.append(root_path.resolve(strict=True))

        self._allowed_roots = tuple(resolved_roots)
        self._allowed_extensions = tuple(
            ext.lower() if ext.startswith(".") else f".{ext.lower()}"
            for ext in allowed_extensions
        )
        self._max_files = max_files
        self._max_file_bytes = max_file_bytes
        self._max_total_bytes = max_total_bytes

    def _resolve_repo_root(self, location: str) -> Path:
        if not self._allowed_roots:
            raise InvalidInputError("No approved local repository roots are configured.")

        raw = location.strip()
        if not raw or "\x00" in raw:
            raise InvalidInputError("Local repository location must be non-empty.")

        norm_parts = raw.replace("\\", "/").split("/")
        if ".." in norm_parts:
            raise InvalidInputError("Path traversal ('..') is forbidden in repository location.")

        candidate = Path(raw)
        matches: list[Path] = []
        if candidate.is_absolute():
            if candidate.is_symlink():
                raise InvalidInputError("Symlink repository roots are forbidden.")
            if candidate.exists():
                resolved = candidate.resolve(strict=True)
                if any(resolved.is_relative_to(root) for root in self._allowed_roots):
                    matches.append(resolved)
        else:
            for root in self._allowed_roots:
                joined = root / candidate
                # Reject symlinks anywhere along the requested relative path before resolving.
                if self._contains_symlink(root, candidate):
                    raise InvalidInputError("Symlinks are forbidden inside repository paths.")
                if joined.exists():
                    resolved = joined.resolve(strict=True)
                    if resolved.is_relative_to(root):
                        matches.append(resolved)

        if not matches:
            raise InvalidInputError(
                "Repository location does not resolve inside any approved local root.",
                details={"location": raw},
            )

        repo_dir = matches[0]
        if not repo_dir.is_dir():
            raise InvalidInputError("Repository location must point to a directory.")
        return repo_dir

    @staticmethod
    def _contains_symlink(root: Path, rel_path: Path) -> bool:
        current = root
        for part in rel_path.parts:
            current = current / part
            if current.is_symlink():
                return True
        return False

    def read(self, source: RepoInput) -> Iterable[FileCandidate]:
        """Yield deterministic, normalized FileCandidate entries within configured caps."""
        if source.kind != RepoSourceKind.LOCAL:
            raise InvalidInputError(
                "LocalRepositoryReader only accepts RepoSourceKind.LOCAL sources.",
                details={"kind": source.kind.value},
            )

        repo_root = self._resolve_repo_root(source.location)
        candidates: list[FileCandidate] = []
        total_bytes = 0

        for dirpath, dirnames, filenames in os.walk(repo_root, followlinks=False):
            current_dir = Path(dirpath)
            # Prune excluded and symlinked directories deterministically.
            kept_dirs: list[str] = []
            for dname in sorted(dirnames):
                if dname in EXCLUDED_DIRS or dname.startswith(".") and dname in EXCLUDED_DIRS:
                    continue
                if (current_dir / dname).is_symlink():
                    continue
                kept_dirs.append(dname)
            dirnames[:] = kept_dirs

            for fname in sorted(filenames):
                file_path = current_dir / fname
                if file_path.is_symlink():
                    continue
                if _is_secret_filename(fname):
                    continue
                if (
                    self._allowed_extensions
                    and file_path.suffix.lower() not in self._allowed_extensions
                ):
                    continue

                raw_bytes = file_path.read_bytes()
                if b"\x00" in raw_bytes:
                    # Skip binary content even if given a text extension.
                    continue

                byte_len = len(raw_bytes)
                if byte_len > self._max_file_bytes:
                    raise BudgetExceededError(
                        "Source file exceeds max_file_bytes limit.",
                        details={
                            "path": file_path.relative_to(repo_root).as_posix(),
                            "bytes": byte_len,
                            "max_file_bytes": self._max_file_bytes,
                        },
                    )

                if len(candidates) + 1 > self._max_files:
                    raise BudgetExceededError(
                        "Repository exceeds max_files limit.",
                        details={"max_files": self._max_files},
                    )

                total_bytes += byte_len
                if total_bytes > self._max_total_bytes:
                    raise BudgetExceededError(
                        "Repository exceeds max_total_bytes limit.",
                        details={"max_total_bytes": self._max_total_bytes},
                    )

                try:
                    decoded = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    # Skip non-UTF-8 files cleanly rather than silently corrupting characters.
                    continue

                normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
                content_hash = (
                    f"sha256:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"
                )
                line_count = 0 if normalized == "" else len(normalized.splitlines())
                rel_posix = file_path.relative_to(repo_root).as_posix()

                candidates.append(
                    FileCandidate(
                        path=rel_posix,
                        content=normalized,
                        content_hash=content_hash,
                        language=_language_for_path(file_path),
                        line_count=line_count,
                    )
                )

        return candidates
