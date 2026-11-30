"""
Purpose:
    Verify BaselineLineChunker produces accurate 1-based inclusive line spans,
    handles overlaps without redundant trailing chunks, returns empty lists for
    empty files, and splits oversized lines/windows without silent truncation.

Coverage:
    - Parameter validation (chunk_lines > 0, 0 <= overlap_lines < chunk_lines).
    - Empty and whitespace-only files yield [].
    - Exact overlapping windows on multi-line files with no redundant trailing chunk.
    - Oversized single lines and oversized char windows split without dropping text.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_baseline_chunker.py -v

Expected Results:
    All tests pass with exit code 0.
"""

from __future__ import annotations

import hashlib

import pytest

from app.contracts.models import SourceFile, new_entity_id
from app.core.errors import InvalidInputError
from app.parsing.chunker import BaselineLineChunker


def _make_source_file(content: str, path: str = "app/mod.py") -> SourceFile:
    return SourceFile(
        id=new_entity_id(),
        snapshot_id=new_entity_id(),
        path=path,
        content=content,
        content_hash=f"sha256:{hashlib.sha256(content.encode('utf-8')).hexdigest()}",
        language="python",
        line_count=0 if content == "" else len(content.splitlines()),
    )


def test_chunker_rejects_invalid_window_parameters() -> None:
    with pytest.raises(InvalidInputError):
        BaselineLineChunker(chunk_lines=0)
    with pytest.raises(InvalidInputError):
        BaselineLineChunker(chunk_lines=10, overlap_lines=10)
    with pytest.raises(InvalidInputError):
        BaselineLineChunker(chunk_lines=10, overlap_lines=-1)


def test_empty_and_whitespace_files_return_empty_chunk_list() -> None:
    chunker = BaselineLineChunker()
    assert chunker.chunk(_make_source_file("")) == []
    assert chunker.chunk(_make_source_file("   \n\t\n")) == []


def test_overlapping_windows_and_no_redundant_trailing_chunk() -> None:
    lines = [f"line_{idx} = {idx}" for idx in range(1, 13)]  # 12 lines
    chunker = BaselineLineChunker(chunk_lines=5, overlap_lines=2, max_chunk_chars=5000)
    chunks = chunker.chunk(_make_source_file("\n".join(lines) + "\n"))

    # Windows: [1..5], [4..8], [7..11], [10..12]
    assert [(c.start_line, c.end_line) for c in chunks] == [
        (1, 5),
        (4, 8),
        (7, 11),
        (10, 12),
    ]
    assert chunks[0].text.startswith("line_1 = 1")
    assert chunks[-1].text.endswith("line_12 = 12")
    assert all(c.symbol_id is None for c in chunks)


def test_small_file_produces_single_chunk_without_trailing_duplicate() -> None:
    content = "def hello():\n    return 'world'\n"
    chunks = BaselineLineChunker(chunk_lines=80, overlap_lines=20).chunk(
        _make_source_file(content)
    )
    assert len(chunks) == 1
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 2)


def test_oversized_single_line_splits_without_silent_truncation() -> None:
    long_line = "x = '" + ("a" * 240) + "'"
    chunker = BaselineLineChunker(chunk_lines=10, overlap_lines=2, max_chunk_chars=100)
    chunks = chunker.chunk(_make_source_file(long_line))

    assert len(chunks) == 3
    assert all(c.start_line == 1 and c.end_line == 1 for c in chunks)
    assert "".join(c.text for c in chunks) == long_line
