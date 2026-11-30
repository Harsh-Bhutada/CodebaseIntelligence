"""Conservative static dependency and call graph builder implementing GraphBuilder."""

from __future__ import annotations

import ast
import builtins
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.contracts.models import (
    Edge,
    EdgeKind,
    EntityId,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    ImportRef,
    ParseResult,
    SourceFile,
    Symbol,
    SymbolKind,
    UnresolvedReference,
)
from app.core.errors import InvalidInputError
from app.parsing.ast_parser import _decorator_aware_start_line, module_name_from_posix_path

_GRAPH_UUID_NAMESPACE = uuid.UUID("e4c721f0-5a19-4f88-8b2d-9c441e008100")
_BUILTIN_NAMES: frozenset[str] = frozenset(dir(builtins))


def _det_id(snapshot_id: str, category: str, *parts: str) -> str:
    seed = ":".join((snapshot_id, category, *parts))
    return str(uuid.uuid5(_GRAPH_UUID_NAMESPACE, seed))


def _attr_chain(node: ast.AST) -> str | None:
    """Return dotted attribute/name string if expression is a pure Name/Attribute chain."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _attr_chain(node.value)
        if prefix is not None:
            return f"{prefix}.{node.attr}"
    return None


@dataclass(frozen=True)
class _CallSite:
    caller_symbol_id: str | None
    caller_qname: str | None
    caller_class_qname: str | None
    callee_expr: str
    is_dynamic: bool
    line: int


@dataclass(frozen=True)
class _BaseSite:
    class_symbol_id: str
    base_expr: str
    line: int


@dataclass(frozen=True)
class _Binding:
    kind: str  # "module" | "symbol" | "external" | "ambiguous"
    target_id: str | None  # file_id for module, symbol_id for symbol
    module_name: str | None = None
    reason: str | None = None


class _FileRelationVisitor(ast.NodeVisitor):
    """Single-pass AST visitor extracting class bases and call sites per lexical scope."""

    def __init__(
        self,
        file: SourceFile,
        symbol_lookup: dict[tuple[str, int], Symbol],
    ) -> None:
        self._module_name = module_name_from_posix_path(file.path)
        self._symbol_lookup = symbol_lookup
        self._scope_stack: list[tuple[str, str | None, SymbolKind | None]] = []
        self.calls: list[_CallSite] = []
        self.bases: list[_BaseSite] = []

    def _current_symbol_id(self) -> str | None:
        return self._scope_stack[-1][1] if self._scope_stack else None

    def _enclosing_class_qname(self) -> str | None:
        for qname, _sid, kind in reversed(self._scope_stack):
            if kind == SymbolKind.CLASS:
                return qname
        return None

    def _resolve_entered_symbol(
        self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
    ) -> tuple[str, str | None, SymbolKind | None]:
        parent_qname = self._scope_stack[-1][0] if self._scope_stack else self._module_name
        qname = f"{parent_qname}.{node.name}" if parent_qname else node.name
        start_line = max(1, _decorator_aware_start_line(node))
        sym = self._symbol_lookup.get((qname, start_line))
        return (qname, sym.id if sym else None, sym.kind if sym else None)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        for dec in node.decorator_list:
            self.visit(dec)
        qname, sym_id, sym_kind = self._resolve_entered_symbol(node)
        if sym_id is not None:
            for base in node.bases:
                expr = _attr_chain(base)
                if expr is not None:
                    self.bases.append(
                        _BaseSite(class_symbol_id=sym_id, base_expr=expr, line=base.lineno)
                    )
                self.visit(base)
        self._scope_stack.append((qname, sym_id, sym_kind))
        for stmt in node.body:
            self.visit(stmt)
        self._scope_stack.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        qname, sym_id, sym_kind = self._resolve_entered_symbol(node)
        self._scope_stack.append((qname, sym_id, sym_kind))
        for stmt in node.body:
            self.visit(stmt)
        self._scope_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._visit_func(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        expr = _attr_chain(node.func)
        self.calls.append(
            _CallSite(
                caller_symbol_id=self._current_symbol_id(),
                caller_qname=self._scope_stack[-1][0] if self._scope_stack else None,
                caller_class_qname=self._enclosing_class_qname(),
                callee_expr=expr or ast.unparse(node.func)[:120],
                is_dynamic=expr is None,
                line=node.lineno,
            )
        )
        self.generic_visit(node)


class _RepoModuleMap:
    """Repository module index supporting flat and src/ layouts with ambiguity detection."""

    def __init__(self, python_files: Sequence[SourceFile]) -> None:
        self.module_to_files: dict[str, list[SourceFile]] = defaultdict(list)
        self.package_dirs: set[str] = set()
        self.has_src_init = any(f.path == "src/__init__.py" for f in python_files)

        for sf in python_files:
            root_mod = module_name_from_posix_path(sf.path)
            self.module_to_files[root_mod].append(sf)
            self._record_parent_packages(root_mod, is_init=sf.path.endswith("__init__.py"))

            if not self.has_src_init and sf.path.startswith("src/"):
                stripped_path = sf.path[len("src/") :]
                src_mod = module_name_from_posix_path(stripped_path)
                if src_mod and src_mod != root_mod:
                    self.module_to_files[src_mod].append(sf)
                    self._record_parent_packages(
                        src_mod, is_init=stripped_path.endswith("__init__.py")
                    )

        # Deduplicate files per module name while preserving conflict detection.
        for mod_name, items in self.module_to_files.items():
            unique_by_id = {f.id: f for f in items}
            self.module_to_files[mod_name] = sorted(unique_by_id.values(), key=lambda f: f.path)

    def _record_parent_packages(self, mod_name: str, *, is_init: bool) -> None:
        parts = mod_name.split(".")
        if is_init:
            for i in range(1, len(parts) + 1):
                self.package_dirs.add(".".join(parts[:i]))
        else:
            for i in range(1, len(parts)):
                self.package_dirs.add(".".join(parts[:i]))

    def canonical_module_for_file(self, sf: SourceFile) -> str:
        """Return the primary dotted module name used for relative import anchoring."""
        if not self.has_src_init and sf.path.startswith("src/"):
            return module_name_from_posix_path(sf.path[len("src/") :])
        return module_name_from_posix_path(sf.path)

    def resolve_module(self, module_name: str) -> tuple[str, SourceFile | None]:
        """Resolve module name to ('resolved', file), 'ambiguous', 'namespace', or 'missing'."""
        matches = self.module_to_files.get(module_name)
        if matches:
            if len(matches) == 1:
                return ("resolved", matches[0])
            return ("ambiguous", None)
        if module_name in self.package_dirs:
            return ("namespace", None)
        return ("missing", None)

    def resolve_import_module(
        self, importing_file: SourceFile, raw_module: str
    ) -> tuple[str, str, SourceFile | None]:
        """Resolve absolute or dot-prefixed relative module strings cleanly."""
        if not raw_module.startswith("."):
            status, target = self.resolve_module(raw_module)
            return (status, raw_module, target)

        dots = len(raw_module) - len(raw_module.lstrip("."))
        remainder = raw_module[dots:]
        is_init = PurePosixPath(importing_file.path).name == "__init__.py"
        mod_parts = self.canonical_module_for_file(importing_file).split(".")
        anchor = mod_parts if is_init else mod_parts[:-1]

        pops = dots - 1
        if pops > len(anchor):
            return ("escaped", raw_module, None)

        base_parts = anchor[: len(anchor) - pops]
        if remainder:
            target_mod = ".".join([*base_parts, *remainder.split(".")])
        else:
            target_mod = ".".join(base_parts)
        if not target_mod:
            return ("escaped", raw_module, None)

        status, target = self.resolve_module(target_mod)
        return (status, target_mod, target)


class StaticGraphBuilder:
    """Builds a deterministic snapshot dependency and conservative call graph."""

    def build(
        self,
        snapshot_id: EntityId,
        files: Sequence[SourceFile],
        parse_results: Sequence[ParseResult],
    ) -> GraphResult:
        if len(files) != len(parse_results):
            raise InvalidInputError(
                "files and parse_results must have identical lengths.",
                details={"files": len(files), "parse_results": len(parse_results)},
            )

        for sf in files:
            if sf.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "All SourceFile entries must belong to the target snapshot_id.",
                    details={"expected": snapshot_id, "actual": sf.snapshot_id},
                )

        nodes: list[GraphNode] = []
        edges_by_key: dict[tuple[str, str, str, str, int], Edge] = {}
        unresolved_by_key: dict[tuple[str, int, str, str], UnresolvedReference] = {}

        file_node_by_file_id: dict[str, str] = {}
        symbol_node_by_symbol_id: dict[str, str] = {}
        symbols_by_file_id: dict[str, list[Symbol]] = {}
        top_symbols_by_file_id: dict[str, dict[str, list[Symbol]]] = {}
        symbols_by_qname_by_file: dict[str, dict[str, list[Symbol]]] = {}
        symbol_lookup_by_file: dict[str, dict[tuple[str, int], Symbol]] = {}

        python_files = [sf for sf in files if sf.language.lower() == "python"]
        module_map = _RepoModuleMap(python_files)

        # 1. Create FILE and SYMBOL nodes + DEFINES edges.
        for sf, pr in zip(files, parse_results, strict=True):
            f_node_id = _det_id(snapshot_id, "file_node", sf.id)
            file_node_by_file_id[sf.id] = f_node_id
            nodes.append(
                GraphNode(
                    id=f_node_id,
                    snapshot_id=snapshot_id,
                    file_id=sf.id,
                    symbol_id=None,
                    kind=GraphNodeKind.FILE,
                    label=sf.path,
                )
            )

            symbols_by_file_id[sf.id] = list(pr.symbols)
            top_map: dict[str, list[Symbol]] = defaultdict(list)
            qname_map: dict[str, list[Symbol]] = defaultdict(list)
            lookup: dict[tuple[str, int], Symbol] = {}

            for sym in pr.symbols:
                s_node_id = _det_id(snapshot_id, "symbol_node", sym.id)
                symbol_node_by_symbol_id[sym.id] = s_node_id
                nodes.append(
                    GraphNode(
                        id=s_node_id,
                        snapshot_id=snapshot_id,
                        file_id=sf.id,
                        symbol_id=sym.id,
                        kind=GraphNodeKind.SYMBOL,
                        label=sym.qualified_name,
                    )
                )
                short_name = sym.qualified_name.rsplit(".", 1)[-1]
                if sym.parent_id is None:
                    top_map[short_name].append(sym)
                qname_map[sym.qualified_name].append(sym)
                lookup[(sym.qualified_name, sym.start_line)] = sym

            top_symbols_by_file_id[sf.id] = top_map
            symbols_by_qname_by_file[sf.id] = qname_map
            symbol_lookup_by_file[sf.id] = lookup

            for sym in pr.symbols:
                parent_node_id = (
                    symbol_node_by_symbol_id.get(sym.parent_id, f_node_id)
                    if sym.parent_id is not None
                    else f_node_id
                )
                self._add_edge(
                    edges_by_key,
                    snapshot_id=snapshot_id,
                    source_id=parent_node_id,
                    target_id=symbol_node_by_symbol_id[sym.id],
                    kind=EdgeKind.DEFINES,
                    confidence=1.0,
                    evidence_file_id=sf.id,
                    evidence_line=sym.start_line,
                )

        # 2. Resolve IMPORTS and record local bindings per file.
        bindings_by_file: dict[str, dict[str, _Binding]] = {}
        for sf, pr in zip(files, parse_results, strict=True):
            f_bindings: dict[str, _Binding] = {}
            src_node = file_node_by_file_id[sf.id]
            for imp in pr.imports:
                self._process_import(
                    snapshot_id=snapshot_id,
                    sf=sf,
                    src_node=src_node,
                    imp=imp,
                    module_map=module_map,
                    file_node_by_file_id=file_node_by_file_id,
                    top_symbols_by_file_id=top_symbols_by_file_id,
                    bindings=f_bindings,
                    edges_by_key=edges_by_key,
                    unresolved_by_key=unresolved_by_key,
                )
            bindings_by_file[sf.id] = f_bindings

        # 3. Single AST parse per valid Python file for INHERITS and conservative CALLS.
        for sf, pr in zip(files, parse_results, strict=True):
            if sf.language.lower() != "python":
                continue
            if any(d.severity == "error" for d in pr.diagnostics):
                continue
            try:
                tree = ast.parse(sf.content, filename=sf.path, type_comments=False)
            except (SyntaxError, IndentationError, ValueError):
                continue

            visitor = _FileRelationVisitor(sf, symbol_lookup_by_file[sf.id])
            visitor.visit(tree)

            f_bindings = bindings_by_file[sf.id]
            f_top_syms = top_symbols_by_file_id[sf.id]
            f_qnames = symbols_by_qname_by_file[sf.id]

            for base_site in visitor.bases:
                self._resolve_base_site(
                    snapshot_id=snapshot_id,
                    sf=sf,
                    base_site=base_site,
                    f_bindings=f_bindings,
                    f_top_syms=f_top_syms,
                    top_symbols_by_file_id=top_symbols_by_file_id,
                    symbol_node_by_symbol_id=symbol_node_by_symbol_id,
                    edges_by_key=edges_by_key,
                    unresolved_by_key=unresolved_by_key,
                )

            for call_site in visitor.calls:
                self._resolve_call_site(
                    snapshot_id=snapshot_id,
                    sf=sf,
                    call_site=call_site,
                    f_bindings=f_bindings,
                    f_top_syms=f_top_syms,
                    f_qnames=f_qnames,
                    top_symbols_by_file_id=top_symbols_by_file_id,
                    file_node_by_file_id=file_node_by_file_id,
                    symbol_node_by_symbol_id=symbol_node_by_symbol_id,
                    edges_by_key=edges_by_key,
                    unresolved_by_key=unresolved_by_key,
                )

        sorted_nodes = sorted(nodes, key=lambda n: (n.kind.value, n.label, n.id))
        sorted_edges = sorted(
            edges_by_key.values(),
            key=lambda e: (
                e.kind.value,
                e.source_id,
                e.target_id,
                e.evidence_file_id,
                e.evidence_line,
            ),
        )
        sorted_unresolved = sorted(
            unresolved_by_key.values(),
            key=lambda u: (u.evidence_file_id, u.evidence_line, u.kind.value, u.target_name),
        )
        return GraphResult(
            nodes=sorted_nodes,
            edges=sorted_edges,
            unresolved=sorted_unresolved,
        )

    def _add_edge(
        self,
        edges_by_key: dict[tuple[str, str, str, str, int], Edge],
        *,
        snapshot_id: str,
        source_id: str,
        target_id: str,
        kind: EdgeKind,
        confidence: float,
        evidence_file_id: str,
        evidence_line: int,
    ) -> None:
        key = (source_id, target_id, kind.value, evidence_file_id, evidence_line)
        if key in edges_by_key:
            return
        edges_by_key[key] = Edge(
            id=_det_id(snapshot_id, "edge", *map(str, key)),
            snapshot_id=snapshot_id,
            source_id=source_id,
            target_id=target_id,
            kind=kind,
            confidence=confidence,
            evidence_file_id=evidence_file_id,
            evidence_line=evidence_line,
        )

    def _add_unresolved(
        self,
        unresolved_by_key: dict[tuple[str, int, str, str], UnresolvedReference],
        *,
        snapshot_id: str,
        evidence_file_id: str,
        evidence_line: int,
        target_name: str,
        kind: EdgeKind,
        reason: str,
    ) -> None:
        key = (evidence_file_id, evidence_line, kind.value, target_name)
        if key in unresolved_by_key:
            return
        unresolved_by_key[key] = UnresolvedReference(
            id=_det_id(snapshot_id, "unresolved", *map(str, key), reason),
            snapshot_id=snapshot_id,
            evidence_file_id=evidence_file_id,
            evidence_line=evidence_line,
            target_name=target_name,
            kind=kind,
            reason=reason,
        )

    def _process_import(
        self,
        *,
        snapshot_id: str,
        sf: SourceFile,
        src_node: str,
        imp: ImportRef,
        module_map: _RepoModuleMap,
        file_node_by_file_id: dict[str, str],
        top_symbols_by_file_id: dict[str, dict[str, list[Symbol]]],
        bindings: dict[str, _Binding],
        edges_by_key: dict[tuple[str, str, str, str, int], Edge],
        unresolved_by_key: dict[tuple[str, int, str, str], UnresolvedReference],
    ) -> None:
        status, resolved_mod, target_file = module_map.resolve_import_module(sf, imp.module)

        if imp.imported_name is None:
            # `import a.b` or `import a.b as alias`
            local_name = imp.alias or imp.module.split(".")[0]
            if status == "resolved" and target_file is not None:
                self._add_edge(
                    edges_by_key,
                    snapshot_id=snapshot_id,
                    source_id=src_node,
                    target_id=file_node_by_file_id[target_file.id],
                    kind=EdgeKind.IMPORTS,
                    confidence=1.0,
                    evidence_file_id=sf.id,
                    evidence_line=imp.line,
                )
                if imp.alias or "." not in imp.module:
                    bindings[local_name] = _Binding("module", target_file.id, resolved_mod)
                else:
                    # `import pkg.mod` binds `pkg`; also record full dotted key for `pkg.mod.fn()`
                    bindings[imp.module] = _Binding("module", target_file.id, resolved_mod)
            elif status == "ambiguous":
                bindings[local_name] = _Binding(
                    "ambiguous", None, resolved_mod, "ambiguous_module_name"
                )
                self._add_unresolved(
                    unresolved_by_key,
                    snapshot_id=snapshot_id,
                    evidence_file_id=sf.id,
                    evidence_line=imp.line,
                    target_name=imp.module,
                    kind=EdgeKind.IMPORTS,
                    reason="ambiguous_module_name",
                )
            else:
                bindings[local_name] = _Binding(
                    "external", None, resolved_mod, "external_or_unindexed_module"
                )
                self._add_unresolved(
                    unresolved_by_key,
                    snapshot_id=snapshot_id,
                    evidence_file_id=sf.id,
                    evidence_line=imp.line,
                    target_name=imp.module,
                    kind=EdgeKind.IMPORTS,
                    reason="external_or_unindexed_module",
                )
            return

        # `from mod import name [as alias]`
        local_name = imp.alias or imp.imported_name
        if status == "escaped":
            self._add_unresolved(
                unresolved_by_key,
                snapshot_id=snapshot_id,
                evidence_file_id=sf.id,
                evidence_line=imp.line,
                target_name=f"{imp.module}:{imp.imported_name}",
                kind=EdgeKind.IMPORTS,
                reason="relative_import_escapes_root",
            )
            return

        if status == "ambiguous":
            bindings[local_name] = _Binding(
                "ambiguous", None, resolved_mod, "ambiguous_module_name"
            )
            self._add_unresolved(
                unresolved_by_key,
                snapshot_id=snapshot_id,
                evidence_file_id=sf.id,
                evidence_line=imp.line,
                target_name=f"{resolved_mod}.{imp.imported_name}",
                kind=EdgeKind.IMPORTS,
                reason="ambiguous_module_name",
            )
            return

        # Check submodule form `from pkg import submod` first (supports namespace packages too).
        if imp.imported_name != "*":
            submod_name = f"{resolved_mod}.{imp.imported_name}"
            sub_status, sub_file = module_map.resolve_module(submod_name)
            if sub_status == "resolved" and sub_file is not None:
                self._add_edge(
                    edges_by_key,
                    snapshot_id=snapshot_id,
                    source_id=src_node,
                    target_id=file_node_by_file_id[sub_file.id],
                    kind=EdgeKind.IMPORTS,
                    confidence=1.0,
                    evidence_file_id=sf.id,
                    evidence_line=imp.line,
                )
                bindings[local_name] = _Binding("module", sub_file.id, submod_name)
                return
            if sub_status == "ambiguous":
                bindings[local_name] = _Binding(
                    "ambiguous", None, submod_name, "ambiguous_module_name"
                )
                self._add_unresolved(
                    unresolved_by_key,
                    snapshot_id=snapshot_id,
                    evidence_file_id=sf.id,
                    evidence_line=imp.line,
                    target_name=submod_name,
                    kind=EdgeKind.IMPORTS,
                    reason="ambiguous_module_name",
                )
                return

        if status == "resolved" and target_file is not None:
            self._add_edge(
                edges_by_key,
                snapshot_id=snapshot_id,
                source_id=src_node,
                target_id=file_node_by_file_id[target_file.id],
                kind=EdgeKind.IMPORTS,
                confidence=1.0,
                evidence_file_id=sf.id,
                evidence_line=imp.line,
            )
            if imp.imported_name != "*":
                syms = top_symbols_by_file_id.get(target_file.id, {}).get(imp.imported_name, [])
                if len(syms) == 1:
                    bindings[local_name] = _Binding("symbol", syms[0].id, resolved_mod)
                elif len(syms) > 1:
                    bindings[local_name] = _Binding(
                        "ambiguous", None, resolved_mod, "ambiguous_imported_symbol"
                    )
                else:
                    bindings[local_name] = _Binding("module", target_file.id, resolved_mod)
            return

        reason = (
            "namespace_package_target_missing"
            if status == "namespace"
            else "external_or_unindexed_module"
        )
        bindings[local_name] = _Binding("external", None, resolved_mod, reason)
        self._add_unresolved(
            unresolved_by_key,
            snapshot_id=snapshot_id,
            evidence_file_id=sf.id,
            evidence_line=imp.line,
            target_name=f"{resolved_mod}.{imp.imported_name}",
            kind=EdgeKind.IMPORTS,
            reason=reason,
        )

    def _resolve_symbol_expr(
        self,
        *,
        expr: str,
        f_bindings: dict[str, _Binding],
        f_top_syms: dict[str, list[Symbol]],
        top_symbols_by_file_id: dict[str, dict[str, list[Symbol]]],
        expected_class_only: bool = False,
    ) -> tuple[str, Symbol | None, str]:
        """Resolve an un-dotted or module-qualified symbol expression conservatively."""
        if "." not in expr:
            local_matches = f_top_syms.get(expr, [])
            if expected_class_only:
                local_matches = [s for s in local_matches if s.kind == SymbolKind.CLASS]
            if len(local_matches) == 1:
                return ("resolved", local_matches[0], "")
            if len(local_matches) > 1:
                return ("ambiguous", None, "ambiguous_local_symbol")

            binding = f_bindings.get(expr)
            if binding is None:
                if expr in _BUILTIN_NAMES:
                    return ("builtin", None, "")
                return ("missing", None, "unresolved_name")
            if binding.kind == "symbol" and binding.target_id is not None:
                # Look up symbol object across files
                for file_syms in top_symbols_by_file_id.values():
                    for sym_list in file_syms.values():
                        for sym in sym_list:
                            if sym.id == binding.target_id:
                                return ("resolved", sym, "")
            if binding.kind == "ambiguous":
                return ("ambiguous", None, binding.reason or "ambiguous_binding")
            if binding.kind == "external":
                return ("external", None, binding.reason or "external_reference")
            return ("missing", None, "unresolved_binding")

        # Dotted expression: check `mod_alias.Symbol` or `pkg.mod.Symbol`
        mod_part, attr_name = expr.rsplit(".", 1)
        binding = f_bindings.get(mod_part)
        if binding is None:
            root_part = expr.split(".", 1)[0]
            root_binding = f_bindings.get(root_part)
            if root_binding is not None and root_binding.kind == "external":
                return ("external", None, "external_reference")
            return ("missing", None, "dynamic_or_ambiguous_reference")

        if binding.kind == "module" and binding.target_id is not None:
            target_syms = top_symbols_by_file_id.get(binding.target_id, {}).get(attr_name, [])
            if expected_class_only:
                target_syms = [s for s in target_syms if s.kind == SymbolKind.CLASS]
            if len(target_syms) == 1:
                return ("resolved", target_syms[0], "")
            if len(target_syms) > 1:
                return ("ambiguous", None, "ambiguous_module_member")
            return ("missing", None, "unresolved_module_member")
        if binding.kind == "ambiguous":
            return ("ambiguous", None, binding.reason or "ambiguous_module_name")
        if binding.kind == "external":
            return ("external", None, binding.reason or "external_reference")
        return ("missing", None, "dynamic_or_ambiguous_reference")

    def _resolve_base_site(
        self,
        *,
        snapshot_id: str,
        sf: SourceFile,
        base_site: _BaseSite,
        f_bindings: dict[str, _Binding],
        f_top_syms: dict[str, list[Symbol]],
        top_symbols_by_file_id: dict[str, dict[str, list[Symbol]]],
        symbol_node_by_symbol_id: dict[str, str],
        edges_by_key: dict[tuple[str, str, str, str, int], Edge],
        unresolved_by_key: dict[tuple[str, int, str, str], UnresolvedReference],
    ) -> None:
        status, target_sym, reason = self._resolve_symbol_expr(
            expr=base_site.base_expr,
            f_bindings=f_bindings,
            f_top_syms=f_top_syms,
            top_symbols_by_file_id=top_symbols_by_file_id,
            expected_class_only=True,
        )
        if status == "builtin":
            return
        if status == "resolved" and target_sym is not None:
            self._add_edge(
                edges_by_key,
                snapshot_id=snapshot_id,
                source_id=symbol_node_by_symbol_id[base_site.class_symbol_id],
                target_id=symbol_node_by_symbol_id[target_sym.id],
                kind=EdgeKind.INHERITS,
                confidence=0.95,
                evidence_file_id=sf.id,
                evidence_line=base_site.line,
            )
            return
        self._add_unresolved(
            unresolved_by_key,
            snapshot_id=snapshot_id,
            evidence_file_id=sf.id,
            evidence_line=base_site.line,
            target_name=base_site.base_expr,
            kind=EdgeKind.INHERITS,
            reason=reason or "unresolved_base_class",
        )

    def _resolve_call_site(
        self,
        *,
        snapshot_id: str,
        sf: SourceFile,
        call_site: _CallSite,
        f_bindings: dict[str, _Binding],
        f_top_syms: dict[str, list[Symbol]],
        f_qnames: dict[str, list[Symbol]],
        top_symbols_by_file_id: dict[str, dict[str, list[Symbol]]],
        file_node_by_file_id: dict[str, str],
        symbol_node_by_symbol_id: dict[str, str],
        edges_by_key: dict[tuple[str, str, str, str, int], Edge],
        unresolved_by_key: dict[tuple[str, int, str, str], UnresolvedReference],
    ) -> None:
        source_node_id = (
            symbol_node_by_symbol_id[call_site.caller_symbol_id]
            if call_site.caller_symbol_id is not None
            else file_node_by_file_id[sf.id]
        )

        if call_site.is_dynamic:
            self._add_unresolved(
                unresolved_by_key,
                snapshot_id=snapshot_id,
                evidence_file_id=sf.id,
                evidence_line=call_site.line,
                target_name=call_site.callee_expr,
                kind=EdgeKind.CALLS,
                reason="dynamic_or_ambiguous_call",
            )
            return

        expr = call_site.callee_expr

        # Check nested/enclosing lexical scopes before top-level bindings for simple names.
        if "." not in expr and call_site.caller_qname:
            parts = call_site.caller_qname.split(".")
            for cut in range(len(parts), 0, -1):
                candidate_qname = ".".join([*parts[:cut], expr])
                nested_matches = f_qnames.get(candidate_qname, [])
                if len(nested_matches) == 1:
                    self._add_edge(
                        edges_by_key,
                        snapshot_id=snapshot_id,
                        source_id=source_node_id,
                        target_id=symbol_node_by_symbol_id[nested_matches[0].id],
                        kind=EdgeKind.CALLS,
                        confidence=1.0,
                        evidence_file_id=sf.id,
                        evidence_line=call_site.line,
                    )
                    return

        # Conservative `self.method()` / `cls.method()` resolution inside same class.
        if (expr.startswith("self.") or expr.startswith("cls.")) and expr.count(".") == 1:
            method_name = expr.split(".", 1)[1]
            if call_site.caller_class_qname:
                target_qname = f"{call_site.caller_class_qname}.{method_name}"
                matches = f_qnames.get(target_qname, [])
                if len(matches) == 1:
                    self._add_edge(
                        edges_by_key,
                        snapshot_id=snapshot_id,
                        source_id=source_node_id,
                        target_id=symbol_node_by_symbol_id[matches[0].id],
                        kind=EdgeKind.CALLS,
                        confidence=0.85,
                        evidence_file_id=sf.id,
                        evidence_line=call_site.line,
                    )
                    return
            self._add_unresolved(
                unresolved_by_key,
                snapshot_id=snapshot_id,
                evidence_file_id=sf.id,
                evidence_line=call_site.line,
                target_name=expr,
                kind=EdgeKind.CALLS,
                reason="unresolved_self_or_cls_call",
            )
            return

        status, target_sym, reason = self._resolve_symbol_expr(
            expr=expr,
            f_bindings=f_bindings,
            f_top_syms=f_top_syms,
            top_symbols_by_file_id=top_symbols_by_file_id,
        )
        if status == "builtin":
            return
        if status == "resolved" and target_sym is not None:
            confidence = 1.0 if "." not in expr else 0.95
            self._add_edge(
                edges_by_key,
                snapshot_id=snapshot_id,
                source_id=source_node_id,
                target_id=symbol_node_by_symbol_id[target_sym.id],
                kind=EdgeKind.CALLS,
                confidence=confidence,
                evidence_file_id=sf.id,
                evidence_line=call_site.line,
            )
            return

        self._add_unresolved(
            unresolved_by_key,
            snapshot_id=snapshot_id,
            evidence_file_id=sf.id,
            evidence_line=call_site.line,
            target_name=expr,
            kind=EdgeKind.CALLS,
            reason=reason or "dynamic_or_ambiguous_call",
        )
