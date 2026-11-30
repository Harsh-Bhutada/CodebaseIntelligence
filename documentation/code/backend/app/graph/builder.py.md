# `backend/app/graph/builder.py`

## Purpose
Implements the frozen `GraphBuilder` protocol (`StaticGraphBuilder`) to construct snapshot-scoped `FILE` and `SYMBOL` nodes, `DEFINES`/`IMPORTS`/`INHERITS`/`CALLS` edges, and explicit `UnresolvedReference` records without executing analyzed code.

## Key Components
- `_RepoModuleMap`: Maps repository-root modules (`pkg/mod.py` -> `pkg.mod`) and applies a deterministic `src/` layout heuristic when `src/__init__.py` is absent. Detects duplicate/conflicting module names and marks them `ambiguous` rather than silently overwriting.
- `_FileRelationVisitor(ast.NodeVisitor)`: Parses each valid Python file **once** during `build()` to collect `ClassDef.bases` and `ast.Call` sites tagged by innermost lexical scope.
- `StaticGraphBuilder.build(snapshot_id, files, parse_results) -> GraphResult`:
  - Resolves relative (`from .x`, `from ..y`) and aliased imports against `_RepoModuleMap`; relative escapes, external/stdlib modules, and ambiguous modules become `UnresolvedReference`s.
  - Resolves direct local/nested/imported calls (`confidence=0.95`–`1.0`) and same-class `self.method()`/`cls.method()` calls (`confidence=0.85`). Dynamic calls (`handlers[key]()`, `getattr(...)()`) become explicit `UnresolvedReference`s.

## Trade-offs & Limitations
- `StaticGraphBuilder` parses `SourceFile.content` once per file to extract call sites and base classes without altering the frozen `ParseResult` contract; internal AST caching can be added later if profiling shows a bottleneck.
- Dynamic attribute chains, monkey-patching, duck-typed receiver methods across files, and runtime `importlib` calls are intentionally left unresolved rather than fabricated.
- Tested in `backend/tests/unit/test_static_graph.py`.

## Interview Questions & Answers
1. **How do you handle `src/` layouts without risking false positives when `src` is a real package?**
   `_RepoModuleMap` checks whether `src/__init__.py` exists; only if absent does it register `src/`-stripped module aliases, and if two files map to the same module name, the module is flagged `ambiguous` instead of silently picking one.
2. **Why omit `builtins` from unresolved `CALLS` while recording external module imports?**
   Recording every `len()` or `str()` call as an unresolved reference creates noise that hides genuine unresolved dynamic calls; keeping external `IMPORTS` explicit while ignoring builtins keeps the unresolved ledger actionable.
