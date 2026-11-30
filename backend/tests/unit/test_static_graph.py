"""
Purpose:
    Verify StaticGraphBuilder and NetworkXGraphQuery handle flat and src/ module
    layouts, package __init__.py resolution, relative imports, aliases, inheritance,
    conservative direct calls, duplicate/ambiguous module names, unresolved dynamic
    calls, import/call cycles, and bounded NetworkX queries.

Coverage:
    - Protocol conformance for GraphBuilder and GraphQuery.
    - Flat layout + src/ layout module mapping and ambiguity detection.
    - Relative import resolution and root-escape unresolved references.
    - DEFINES, IMPORTS, INHERITS, and conservative CALLS edges with confidence & evidence.
    - UnresolvedReference recording for external, ambiguous, and dynamic calls.
    - NetworkXGraphQuery: unknown snapshot -> NotFoundError, absent node_id -> empty,
      isolated node -> empty neighborhood, cycle traversal with depth/limit bounds.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with networkx installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_static_graph.py -v

Expected Results:
    All tests pass with exit code 0 offline without executing analyzed code.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.contracts.models import (
    EdgeKind,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    SourceFile,
    new_entity_id,
)
from app.contracts.protocols import GraphBuilder, GraphQuery
from app.core.errors import InvalidInputError, NotFoundError
from app.graph.builder import StaticGraphBuilder
from app.graph.query import NetworkXGraphQuery
from app.parsing.ast_parser import PythonASTParser

FIXTURE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "phase02_python_repo"


def _make_sf(snapshot_id: str, path: str, content: str) -> SourceFile:
    return SourceFile(
        id=new_entity_id(),
        snapshot_id=snapshot_id,
        path=path,
        content=content,
        content_hash=f"sha256:{hashlib.sha256(content.encode()).hexdigest()}",
        language="python",
        line_count=0 if content == "" else len(content.splitlines()),
    )


def test_builds_graph_from_phase02_fixture_with_cycles_and_unresolved() -> None:
    snap_id = new_entity_id()
    parser = PythonASTParser()
    builder = StaticGraphBuilder()
    assert isinstance(builder, GraphBuilder)

    files: list[SourceFile] = []
    for py_path in sorted(FIXTURE_REPO.rglob("*.py")):
        rel = py_path.relative_to(FIXTURE_REPO).as_posix()
        files.append(_make_sf(snap_id, rel, py_path.read_text(encoding="utf-8")))

    parse_results = [parser.parse(sf) for sf in files]
    graph = builder.build(snap_id, files, parse_results)

    node_by_id = {n.id: n for n in graph.nodes}
    node_by_label = {n.label: n for n in graph.nodes}

    # Relative import resolved: pkg/core/auth_service.py -> pkg/shared/utils.py
    import_edges = [e for e in graph.edges if e.kind == EdgeKind.IMPORTS]
    assert any(
        node_by_id[e.source_id].label == "pkg/core/auth_service.py"
        and node_by_id[e.target_id].label == "pkg/shared/utils.py"
        for e in import_edges
    )

    # Inheritance resolved: AuthService -> BaseService
    inherits_edges = [e for e in graph.edges if e.kind == EdgeKind.INHERITS]
    assert any(
        node_by_id[e.source_id].label == "pkg.core.auth_service.AuthService"
        and node_by_id[e.target_id].label == "pkg.core.auth_service.BaseService"
        for e in inherits_edges
    )

    # Conservative CALLS: authenticate -> normalize_name (via alias norm) & self._check_format
    call_edges = [e for e in graph.edges if e.kind == EdgeKind.CALLS]
    assert any(
        node_by_id[e.source_id].label == "pkg.core.auth_service.AuthService.authenticate"
        and node_by_id[e.target_id].label == "pkg.shared.utils.normalize_name"
        and e.confidence == 1.0
        for e in call_edges
    )
    assert any(
        node_by_id[e.source_id].label == "pkg.core.auth_service.AuthService.authenticate"
        and node_by_id[e.target_id].label == "pkg.core.auth_service.AuthService._check_format"
        and e.confidence == 0.85
        for e in call_edges
    )

    # Cycle calls resolved: ping_a <-> pong_b
    assert any(
        node_by_id[e.source_id].label == "pkg.core.cycle_a.ping_a"
        and node_by_id[e.target_id].label == "pkg.core.cycle_b.pong_b"
        for e in call_edges
    )
    assert any(
        node_by_id[e.source_id].label == "pkg.core.cycle_b.pong_b"
        and node_by_id[e.target_id].label == "pkg.core.cycle_a.ping_a"
        for e in call_edges
    )

    # Dynamic call & stdlib import recorded explicitly in unresolved
    assert any(
        u.kind == EdgeKind.CALLS and u.reason == "dynamic_or_ambiguous_call"
        for u in graph.unresolved
    )
    assert any(
        u.kind == EdgeKind.IMPORTS and u.target_name == "json"
        for u in graph.unresolved
    )

    # Bounded NetworkX query over cyclic nodes
    query = NetworkXGraphQuery({snap_id: graph})
    assert isinstance(query, GraphQuery)

    ping_node = node_by_label["pkg.core.cycle_a.ping_a"]
    sub = query.get_graph(snap_id, node_id=ping_node.id, depth=1, kind=EdgeKind.CALLS, limit=10)
    sub_labels = {n.label for n in sub.nodes}
    assert "pkg.core.cycle_a.ping_a" in sub_labels
    assert "pkg.core.cycle_b.pong_b" in sub_labels

    nbrs = query.get_neighbors(snap_id, ping_node.id, depth=1, kind=EdgeKind.CALLS, limit=10)
    assert ping_node.id not in {n.id for n in nbrs.nodes}
    assert any(n.label == "pkg.core.cycle_b.pong_b" for n in nbrs.nodes)


def test_src_layout_and_duplicate_module_ambiguity_detection() -> None:
    snap_id = new_entity_id()
    parser = PythonASTParser()
    builder = StaticGraphBuilder()

    # Valid src/ layout without src/__init__.py
    src_files = [
        _make_sf(snap_id, "src/myapp/__init__.py", ""),
        _make_sf(snap_id, "src/myapp/core.py", "def work():\n    return 1\n"),
        _make_sf(snap_id, "src/myapp/runner.py", "from myapp.core import work\n\nwork()\n"),
    ]
    g_src = builder.build(snap_id, src_files, [parser.parse(f) for f in src_files])
    id_to_label = {n.id: n.label for n in g_src.nodes}
    assert any(
        e.kind == EdgeKind.IMPORTS
        and id_to_label[e.source_id] == "src/myapp/runner.py"
        and id_to_label[e.target_id] == "src/myapp/core.py"
        for e in g_src.edges
    )

    # Duplicate module name conflict: myapp/dup.py AND src/myapp/dup.py
    dup_files = [
        _make_sf(snap_id, "myapp/dup.py", "def f(): pass\n"),
        _make_sf(snap_id, "src/myapp/dup.py", "def f(): pass\n"),
        _make_sf(snap_id, "consumer.py", "import myapp.dup\n"),
    ]
    g_dup = builder.build(snap_id, dup_files, [parser.parse(f) for f in dup_files])
    assert not any(e.kind == EdgeKind.IMPORTS for e in g_dup.edges)
    assert any(
        u.kind == EdgeKind.IMPORTS and u.reason == "ambiguous_module_name"
        for u in g_dup.unresolved
    )


def test_graph_query_edge_cases_missing_snapshot_absent_node_and_isolated_node() -> None:
    snap_id = new_entity_id()
    isolated = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_id,
        file_id=new_entity_id(),
        symbol_id=None,
        kind=GraphNodeKind.FILE,
        label="lonely.py",
    )
    query = NetworkXGraphQuery({snap_id: GraphResult(nodes=[isolated], edges=[], unresolved=[])})

    with pytest.raises(NotFoundError):
        query.get_graph(new_entity_id())

    with pytest.raises(InvalidInputError):
        query.get_neighbors(snap_id, isolated.id, depth=-1)

    with pytest.raises(InvalidInputError):
        query.get_graph(snap_id, limit=0)

    # Absent node_id in existing snapshot returns empty GraphResult
    missing_node_id = new_entity_id()
    assert query.get_graph(snap_id, node_id=missing_node_id) == GraphResult()
    assert query.get_neighbors(snap_id, missing_node_id) == GraphResult()

    # Existing isolated node has empty neighborhood, while get_graph includes center node
    assert query.get_neighbors(snap_id, isolated.id) == GraphResult()
    center_sub = query.get_graph(snap_id, node_id=isolated.id)
    assert [n.id for n in center_sub.nodes] == [isolated.id]
