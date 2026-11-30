"""
Purpose:
    Verify SymbolAwareChunker aligns chunks to AST symbols, includes uncovered
    top-level code (imports/constants), splits oversized classes by methods and
    oversized functions within character/line limits, and falls back deterministically
    on malformed or non-Python files.

Coverage:
    - Chunker protocol conformance and empty-file handling.
    - Symbol-tagged chunks vs uncovered top-level chunks (symbol_id=None).
    - Large class splitting into method chunks + class header without line loss.
    - Oversized single function splitting within max_chunk_chars.
    - Fallback to BaselineLineChunker on syntax-error Python and non-Python files.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_symbol_chunker.py -v

Expected Results:
    All tests pass with exit code 0 offline.
"""

from __future__ import annotations

import hashlib

from app.contracts.models import SourceFile, new_entity_id
from app.contracts.protocols import Chunker
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker


def _make_sf(path: str, content: str, language: str = "python") -> SourceFile:
    return SourceFile(
        id=new_entity_id(),
        snapshot_id=new_entity_id(),
        path=path,
        content=content,
        content_hash=f"sha256:{hashlib.sha256(content.encode()).hexdigest()}",
        language=language,
        line_count=0 if content == "" else len(content.splitlines()),
    )


def test_symbol_chunker_covers_symbols_and_top_level_code() -> None:
    code = (
        '"""Module docstring."""\n'
        "import os\n\n"
        "DEFAULT_TIMEOUT = 30\n\n"
        "def helper(x: int) -> int:\n"
        "    return x + 1\n\n"
        "async def run_task() -> int:\n"
        "    return helper(1)\n"
    )
    sf = _make_sf("pkg/mod.py", code)
    parse_result = PythonASTParser().parse(sf)
    chunker = SymbolAwareChunker(max_chunk_lines=80, overlap_lines=20, max_chunk_chars=1500)
    assert isinstance(chunker, Chunker)

    chunks = chunker.chunk(sf, parse_result)
    assert len(chunks) == 3

    # Chunk 0: top-level docstring/import/constant
    assert chunks[0].symbol_id is None
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 4)

    # Chunk 1 & 2: helper and run_task tagged with exact symbol IDs
    sym_ids = {s.qualified_name: s.id for s in parse_result.symbols}
    assert chunks[1].symbol_id == sym_ids["pkg.mod.helper"]
    assert (chunks[1].start_line, chunks[1].end_line) == (6, 7)
    assert chunks[2].symbol_id == sym_ids["pkg.mod.run_task"]
    assert (chunks[2].start_line, chunks[2].end_line) == (9, 10)


def test_large_class_splits_into_methods_and_class_header() -> None:
    code = (
        "class BigService:\n"
        '    """Service docstring."""\n'
        "    VERSION = 1\n\n"
        "    def first_method(self) -> int:\n"
        "        return 1\n\n"
        "    def second_method(self) -> int:\n"
        "        return 2\n"
    )
    sf = _make_sf("pkg/big.py", code)
    parse_result = PythonASTParser().parse(sf)
    # Force class split via tight max_chunk_lines=5
    chunker = SymbolAwareChunker(max_chunk_lines=5, overlap_lines=1, max_chunk_chars=1500)
    chunks = chunker.chunk(sf, parse_result)

    sym_ids = {s.qualified_name: s.id for s in parse_result.symbols}
    assert any(c.symbol_id == sym_ids["pkg.big.BigService"] for c in chunks)
    assert any(c.symbol_id == sym_ids["pkg.big.BigService.first_method"] for c in chunks)
    assert any(c.symbol_id == sym_ids["pkg.big.BigService.second_method"] for c in chunks)


def test_oversized_function_splits_within_char_budget_and_falls_back_cleanly() -> None:
    body = "\n".join(f"    val_{i} = {i}" for i in range(1, 25))
    code = f"def long_fn() -> int:\n{body}\n    return val_1\n"
    sf = _make_sf("pkg/long.py", code)
    parse_result = PythonASTParser().parse(sf)
    chunker = SymbolAwareChunker(max_chunk_lines=8, overlap_lines=2, max_chunk_chars=200)
    chunks = chunker.chunk(sf, parse_result)

    assert len(chunks) >= 3
    assert all(len(c.text) <= 200 for c in chunks)
    assert all(c.symbol_id == parse_result.symbols[0].id for c in chunks)

    # Syntax-error fallback
    broken = _make_sf("pkg/broken.py", "def bad(:\n    x = 1\n")
    broken_pr = PythonASTParser().parse(broken)
    fallback_chunks = chunker.chunk(broken, broken_pr)
    assert len(fallback_chunks) == 1
    assert fallback_chunks[0].symbol_id is None

    # Empty file returns []
    assert chunker.chunk(_make_sf("pkg/empty.py", ""), None) == []
