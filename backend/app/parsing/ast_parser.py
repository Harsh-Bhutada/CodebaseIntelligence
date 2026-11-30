"""Deterministic Python AST parser implementing the frozen Parser protocol."""

from __future__ import annotations

import ast
import uuid
from pathlib import PurePosixPath

from app.contracts.models import (
    ImportRef,
    ParseDiagnostic,
    ParseResult,
    SourceFile,
    Symbol,
    SymbolKind,
)

_SYMBOL_UUID_NAMESPACE = uuid.UUID("3d19a471-8c36-4f9b-8e4c-7a1d28c55001")
_IMPORT_UUID_NAMESPACE = uuid.UUID("9f482b62-4b01-41e7-a29f-1e52a9037002")


def module_name_from_posix_path(path: str) -> str:
    """Convert a normalized relative POSIX file path into a dotted module name."""
    pure = PurePosixPath(path)
    if pure.name == "__init__.py":
        parts = pure.parent.parts
        return ".".join(parts) if parts else "__init__"
    return ".".join(pure.with_suffix("").parts)


def _deterministic_symbol_id(
    snapshot_id: str, file_id: str, qualified_name: str, start_line: int
) -> str:
    seed = f"{snapshot_id}:{file_id}:{qualified_name}:{start_line}"
    return str(uuid.uuid5(_SYMBOL_UUID_NAMESPACE, seed))


def _deterministic_import_id(
    file_id: str, module: str, imported_name: str | None, alias: str | None, line: int
) -> str:
    seed = f"{file_id}:{module}:{imported_name or ''}:{alias or ''}:{line}"
    return str(uuid.uuid5(_IMPORT_UUID_NAMESPACE, seed))


def _decorator_aware_start_line(
    node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> int:
    decorator_lines = [d.lineno for d in node.decorator_list if getattr(d, "lineno", None)]
    return min([node.lineno, *decorator_lines])


class _ASTCollector(ast.NodeVisitor):
    """Collects nested symbols with parent links and import references from Python AST."""

    def __init__(self, file: SourceFile) -> None:
        self._file = file
        self._module_name = module_name_from_posix_path(file.path)
        self._scope_stack: list[tuple[str, str, SymbolKind]] = []
        self.symbols: list[Symbol] = []
        self.imports: list[ImportRef] = []

    def _enter_symbol(
        self,
        node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
        kind: SymbolKind,
    ) -> None:
        if self._scope_stack:
            parent_qname, parent_id, _ = self._scope_stack[-1]
            qualified_name = f"{parent_qname}.{node.name}"
        else:
            parent_id = None
            qualified_name = f"{self._module_name}.{node.name}" if self._module_name else node.name

        start_line = max(1, _decorator_aware_start_line(node))
        end_line = max(start_line, int(node.end_lineno or node.lineno))
        symbol_id = _deterministic_symbol_id(
            self._file.snapshot_id,
            self._file.id,
            qualified_name,
            start_line,
        )

        self.symbols.append(
            Symbol(
                id=symbol_id,
                file_id=self._file.id,
                qualified_name=qualified_name,
                kind=kind,
                start_line=start_line,
                end_line=end_line,
                parent_id=parent_id,
            )
        )
        self._scope_stack.append((qualified_name, symbol_id, kind))
        self.generic_visit(node)
        self._scope_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        self._enter_symbol(node, SymbolKind.CLASS)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        parent_kind = self._scope_stack[-1][2] if self._scope_stack else None
        kind = SymbolKind.METHOD if parent_kind == SymbolKind.CLASS else SymbolKind.FUNCTION
        self._enter_symbol(node, kind)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        parent_kind = self._scope_stack[-1][2] if self._scope_stack else None
        kind = (
            SymbolKind.ASYNC_METHOD
            if parent_kind == SymbolKind.CLASS
            else SymbolKind.ASYNC_FUNCTION
        )
        self._enter_symbol(node, kind)

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    id=_deterministic_import_id(
                        self._file.id, alias.name, None, alias.asname, node.lineno
                    ),
                    file_id=self._file.id,
                    module=alias.name,
                    imported_name=None,
                    alias=alias.asname,
                    line=node.lineno,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        module_str = ("." * node.level) + (node.module or "")
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    id=_deterministic_import_id(
                        self._file.id, module_str, alias.name, alias.asname, node.lineno
                    ),
                    file_id=self._file.id,
                    module=module_str,
                    imported_name=alias.name,
                    alias=alias.asname,
                    line=node.lineno,
                )
            )


class PythonASTParser:
    """Parses Python SourceFile contents without executing repository code."""

    def parse(self, file: SourceFile) -> ParseResult:
        """Extract symbols, imports, and per-file syntax diagnostics deterministically."""
        if file.language.lower() != "python":
            return ParseResult(
                symbols=[],
                imports=[],
                diagnostics=[
                    ParseDiagnostic(
                        file_id=file.id,
                        path=file.path,
                        line=None,
                        message=f"AST parsing skipped for non-Python language '{file.language}'.",
                        severity="warning",
                    )
                ],
            )

        try:
            tree = ast.parse(file.content, filename=file.path, type_comments=False)
        except (SyntaxError, IndentationError, ValueError) as exc:
            err_line = getattr(exc, "lineno", None)
            safe_line = int(err_line) if isinstance(err_line, int) and err_line >= 1 else None
            detail = getattr(exc, "msg", None) or str(exc)
            return ParseResult(
                symbols=[],
                imports=[],
                diagnostics=[
                    ParseDiagnostic(
                        file_id=file.id,
                        path=file.path,
                        line=safe_line,
                        message=f"{type(exc).__name__}: {detail}",
                        severity="error",
                    )
                ],
            )

        collector = _ASTCollector(file)
        collector.visit(tree)
        return ParseResult(
            symbols=collector.symbols,
            imports=collector.imports,
            diagnostics=[],
        )
