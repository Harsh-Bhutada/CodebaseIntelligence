# `backend/app/parsing/ast_parser.py`

## Purpose
Implements the frozen `Parser` protocol (`PythonASTParser`) using Python's standard library `ast` module without executing or importing analyzed repository code.

## Classes & Functions
- `module_name_from_posix_path(path: str) -> str`: Maps normalized relative POSIX paths (`pkg/mod.py` -> `pkg.mod`, `pkg/__init__.py` -> `pkg`).
- `_decorator_aware_start_line(node)`: Computes 1-based `start_line` including leading `@decorator` lines.
- `_ASTCollector(ast.NodeVisitor)`: Tracks lexical scope stack to emit `Symbol`s (`CLASS`, `FUNCTION`, `ASYNC_FUNCTION`, `METHOD`, `ASYNC_METHOD`) with deterministic UUIDv5 IDs, dotted `qualified_name`s, `parent_id` links, and `ImportRef`s preserving relative dot prefixes.
- `PythonASTParser.parse(file: SourceFile) -> ParseResult`: Skips non-Python files with a warning diagnostic and catches `SyntaxError` / `IndentationError` / `ValueError` per file as `severity="error"` diagnostics.

## Crucial Code Highlight
`start_line = min([node.lineno, *(d.lineno for d in node.decorator_list)])` ensures decorator lines are preserved inside symbol spans for both graph evidence and `SymbolAwareChunker`.

## Limitations & Testing
- Operates on a single `SourceFile` at a time without repository-wide `src/` layout assumptions.
- Tested in `backend/tests/unit/test_ast_parser.py`.

## Interview Questions & Answers
1. **Why include `decorator_list` line numbers in `Symbol.start_line`?**
   In Python AST, `FunctionDef.lineno` points to the `def` keyword rather than `@decorator` lines above it; including decorators preserves accurate source citations and symbol-aligned chunks.
2. **Why catch syntax errors per file instead of raising?**
   Real repositories often contain draft, Python 2, or intentionally broken test files; recording `ParseDiagnostic(severity="error")` lets valid files in the same snapshot still be indexed and browsed.
