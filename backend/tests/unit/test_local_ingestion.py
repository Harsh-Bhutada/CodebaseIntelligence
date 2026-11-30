"""
Purpose:
    Verify LocalRepositoryReader enforces approved roots, rejects path traversal
    and symlinks, excludes .git/.env/binaries/secret patterns, respects file/byte
    caps, and produces deterministic hashes and line counts.

Coverage:
    - Approved local root ingestion on synthetic sample_python_repo and temp repos.
    - Rejection of empty roots, '..' traversal, outside-root paths, and GitHub kind.
    - Symlink rejection (real symlink if OS permits, plus Path.is_symlink guard check).
    - Exclusion of .git, __pycache__, .venv, .env, *.key, and binary null-byte files.
    - BudgetExceededError on max_files, max_file_bytes, and max_total_bytes.
    - Empty file handling (0 lines) and CRLF -> LF normalization.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with Phase 01 dependencies.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_local_ingestion.py -v

Expected Results:
    All tests pass with exit code 0 without touching outside directories or network.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.contracts.models import RepoInput, RepoSourceKind
from app.core.errors import BudgetExceededError, InvalidInputError
from app.ingestion.local import LocalRepositoryReader


def test_reads_valid_python_files_deterministically_and_excludes_secrets(
    tmp_path: Path,
) -> None:
    repo_dir = tmp_path / "demo_repo"
    (repo_dir / "pkg").mkdir(parents=True)
    (repo_dir / ".git").mkdir()
    (repo_dir / "__pycache__").mkdir()
    (repo_dir / ".venv").mkdir()

    (repo_dir / "pkg" / "b.py").write_bytes(b"def b():\r\n    return 2\r\n")
    (repo_dir / "pkg" / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (repo_dir / "pkg" / "empty.py").write_text("", encoding="utf-8")
    (repo_dir / ".env").write_text("GROQ_API_KEY=secret\n", encoding="utf-8")
    (repo_dir / "private.key").write_text("secret-key\n", encoding="utf-8")
    (repo_dir / ".git" / "ignored.py").write_text("x = 1\n", encoding="utf-8")
    (repo_dir / "__pycache__" / "ignored.py").write_text("x = 1\n", encoding="utf-8")
    (repo_dir / ".venv" / "ignored.py").write_text("x = 1\n", encoding="utf-8")
    (repo_dir / "notes.md").write_text("# readme\n", encoding="utf-8")
    (repo_dir / "binary.py").write_bytes(b"abc\x00def")

    reader = LocalRepositoryReader(allowed_roots=[tmp_path])
    files = list(reader.read(RepoInput(kind=RepoSourceKind.LOCAL, location="demo_repo")))

    assert [f.path for f in files] == ["pkg/a.py", "pkg/b.py", "pkg/empty.py"]
    assert files[1].content == "def b():\n    return 2\n"
    expected_hash = f"sha256:{hashlib.sha256(b'def b():\n    return 2\n').hexdigest()}"
    assert files[1].content_hash == expected_hash
    assert files[1].line_count == 2
    assert files[2].line_count == 0


def test_rejects_unapproved_roots_traversal_and_wrong_source_kind(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (outside / "app.py").write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(InvalidInputError):
        LocalRepositoryReader(allowed_roots=[]).read(
            RepoInput(kind=RepoSourceKind.LOCAL, location="demo")
        )

    reader = LocalRepositoryReader(allowed_roots=[allowed])
    with pytest.raises(InvalidInputError):
        reader.read(RepoInput(kind=RepoSourceKind.LOCAL, location=str(outside)))

    with pytest.raises(ValidationError):
        RepoInput(kind=RepoSourceKind.LOCAL, location="../outside")

    with pytest.raises(InvalidInputError):
        reader.read(
            RepoInput.model_construct(kind=RepoSourceKind.LOCAL, location="../outside")
        )

    with pytest.raises(InvalidInputError):
        reader.read(
            RepoInput(kind=RepoSourceKind.GITHUB, location="https://github.com/org/repo")
        )


def test_skips_or_rejects_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "real.py"
    target.write_text("x = 1\n", encoding="utf-8")

    link_path = repo / "linked.py"
    created_real_symlink = False
    try:
        link_path.symlink_to(target)
        created_real_symlink = True
    except OSError:
        # Windows without Developer Mode may forbid creating symlinks.
        created_real_symlink = False

    reader = LocalRepositoryReader(allowed_roots=[tmp_path])
    if created_real_symlink:
        files = list(reader.read(RepoInput(kind=RepoSourceKind.LOCAL, location="repo")))
        assert [f.path for f in files] == ["real.py"]
    else:
        monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "real.py")
        files = list(reader.read(RepoInput(kind=RepoSourceKind.LOCAL, location="repo")))
        assert files == []


def test_enforces_max_files_max_file_bytes_and_max_total_bytes(tmp_path: Path) -> None:
    repo = tmp_path / "capped"
    repo.mkdir()
    (repo / "a.py").write_text("a" * 30, encoding="utf-8")
    (repo / "b.py").write_text("b" * 30, encoding="utf-8")

    with pytest.raises(BudgetExceededError):
        LocalRepositoryReader(allowed_roots=[tmp_path], max_files=1).read(
            RepoInput(kind=RepoSourceKind.LOCAL, location="capped")
        )

    with pytest.raises(BudgetExceededError):
        LocalRepositoryReader(allowed_roots=[tmp_path], max_file_bytes=20).read(
            RepoInput(kind=RepoSourceKind.LOCAL, location="capped")
        )

    with pytest.raises(BudgetExceededError):
        LocalRepositoryReader(allowed_roots=[tmp_path], max_total_bytes=45).read(
            RepoInput(kind=RepoSourceKind.LOCAL, location="capped")
        )
