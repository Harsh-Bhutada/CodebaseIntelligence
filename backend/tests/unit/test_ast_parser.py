"""
Purpose:
    Verify PythonASTParser extracts nested classes, functions, methods, async functions
    and methods, decorator-inclusive 1-based line spans, relative/aliased imports, and
    per-file syntax diagnostics without executing repository code.

Coverage:
    - Top-level and nested SymbolKinds with accurate parent_id hierarchy and qualified_names.
    - Decorator-inclusive start_line and end_line spans.
    - Absolute, aliased, and relative ImportRef extraction (preserving leading dot levels).
    - SyntaxError / IndentationError isolation returning severity="error" diagnostics.
    - Non-Python file handling returning warning diagnostic.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_ast_parser.py -v

Expected Results:
    All tests pass with exit code 0 offline without executing parsed files.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.contracts.models import SourceFile, SymbolKind, new_entity_id
from app.contracts.protocols import Parser
from app.parsing.ast_parser import PythonASTParser

FIXTURE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "phase02_python_repo"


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


def test_ast_parser_conforms_to_protocol_and_extracts_nested_symbols() -> None:
    parser = PythonASTParser()
    assert isinstance(parser, Parser)

    auth_text = (FIXTURE_REPO / "pkg" / "core" / "auth_service.py").read_text(encoding="utf-8")
    sf = _make_sf("pkg/core/auth_service.py", auth_text)
    result = parser.parse(sf)

    assert result.diagnostics == []
    by_qname = {sym.qualified_name: sym for sym in result.symbols}

    assert by_qname["pkg.core.auth_service.trace_call"].kind == SymbolKind.FUNCTION
    assert by_qname["pkg.core.auth_service.BaseService"].kind == SymbolKind.CLASS
    assert by_qname["pkg.core.auth_service.BaseService.audit"].kind == SymbolKind.METHOD
    assert by_qname["pkg.core.auth_service.AuthService.authenticate"].kind == SymbolKind.METHOD
    assert (
        by_qname["pkg.core.auth_service.AuthService.authenticate._is_nonempty"].kind
        == SymbolKind.FUNCTION
    )
    assert (
        by_qname["pkg.core.auth_service.AuthService.refresh_async"].kind
        == SymbolKind.ASYNC_METHOD
    )

    auth_class = by_qname["pkg.core.auth_service.AuthService"]
    auth_method = by_qname["pkg.core.auth_service.AuthService.authenticate"]
    inner_fn = by_qname["pkg.core.auth_service.AuthService.authenticate._is_nonempty"]

    assert auth_method.parent_id == auth_class.id
    assert inner_fn.parent_id == auth_method.id

    # Decorator @trace_call line must be included in authenticate's start_line
    lines = auth_text.splitlines()
    assert lines[auth_method.start_line - 1].strip() == "@trace_call"
    assert "return _is_nonempty" in lines[auth_method.end_line - 1]


def test_ast_parser_extracts_relative_and_aliased_imports() -> None:
    content = (
        "import json as j\n"
        "from ..shared.utils import normalize_name as norm\n"
        "from . import cycle_b\n"
    )
    sf = _make_sf("pkg/core/sample.py", content)
    result = PythonASTParser().parse(sf)

    assert len(result.imports) == 3
    assert result.imports[0].module == "json"
    assert result.imports[0].imported_name is None
    assert result.imports[0].alias == "j"

    assert result.imports[1].module == "..shared.utils"
    assert result.imports[1].imported_name == "normalize_name"
    assert result.imports[1].alias == "norm"

    assert result.imports[2].module == "."
    assert result.imports[2].imported_name == "cycle_b"


def test_ast_parser_isolates_syntax_errors_and_skips_non_python() -> None:
    bad_sf = _make_sf("pkg/broken.py", "def broken(:\n    pass\n")
    bad_res = PythonASTParser().parse(bad_sf)
    assert bad_res.symbols == []
    assert bad_res.imports == []
    assert len(bad_res.diagnostics) == 1
    assert bad_res.diagnostics[0].severity == "error"
    assert bad_res.diagnostics[0].line == 1

    md_sf = _make_sf("README.md", "# Title\n", language="markdown")
    md_res = PythonASTParser().parse(md_sf)
    assert md_res.symbols == []
    assert len(md_res.diagnostics) == 1
    assert md_res.diagnostics[0].severity == "warning"
