"""Bounded local repository reader implementing the frozen RepositoryReader protocol."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from app.contracts.models import FileCandidate, RepoInput, RepoSourceKind
from app.core.errors import BudgetExceededError, InvalidInputError
from app.ingestion.common import (
    DEFAULT_ALLOWED_EXTENSIONS,
    EXCLUDED_DIRS,
    EXCLUDED_SECRET_PATTERNS,
    build_file_candidate,
    decode_utf8_normalized,
    is_allowed_extension,
    normalize_allowed_extensions,
    validate_ingestion_caps,
)
from app.ingestion.common import (
    is_secret_filename as _is_secret_filename,
)
from app.ingestion.common import (
    language_for_path as _language_for_path,
)

__all__ = [
    "DEFAULT_ALLOWED_EXTENSIONS",
    "EXCLUDED_DIRS",
    "EXCLUDED_SECRET_PATTERNS",
    "LocalRepositoryReader",
    "_is_secret_filename",
    "_language_for_path",
]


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
        validate_ingestion_caps(
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            max_total_bytes=max_total_bytes,
        )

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
        self._allowed_extensions = normalize_allowed_extensions(allowed_extensions)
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
                if not is_allowed_extension(file_path, self._allowed_extensions):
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

                normalized = decode_utf8_normalized(raw_bytes)
                if normalized is None:
                    # Skip non-UTF-8 files cleanly rather than silently corrupting characters.
                    continue

                rel_posix = file_path.relative_to(repo_root).as_posix()
                candidates.append(build_file_candidate(rel_posix, normalized))

        return candidates
