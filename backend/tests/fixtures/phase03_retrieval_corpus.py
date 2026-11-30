"""Synthetic offline retrieval fixture and protocol fakes for Phase 03 testing."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence

from app.contracts.models import (
    Chunk,
    Edge,
    EdgeKind,
    EntityId,
    GraphNode,
    GraphNodeKind,
    GraphResult,
    ImportRef,
    SourceFile,
    Symbol,
    SymbolKind,
    new_entity_id,
)
from app.core.errors import NotFoundError


class FakeSemanticEmbedder:
    """Deterministic 4D embedder modeling semantic similarity without exact identifier match."""

    model_name = "BAAI/bge-small-en-v1.5"
    model_revision = ""
    dimension = 4
    normalize = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            # Dim 0: session/login/auth concepts; Dim 1: invoice/payment/tax concepts;
            # Dim 2: retry/backoff/http concepts; Dim 3: storage/sql concepts.
            raw = [
                1.0
                if any(w in lowered for w in ("login", "session", "credential", "bearer"))
                else 0.05,
                1.0
                if any(w in lowered for w in ("invoice", "payment", "tax", "ledger"))
                else 0.05,
                1.0
                if any(w in lowered for w in ("retry", "backoff", "http", "timeout"))
                else 0.05,
                1.0
                if any(w in lowered for w in ("postgres", "migration", "architecture", "overview"))
                else 0.05,
            ]
            norm = math.sqrt(sum(v * v for v in raw)) or 1.0
            vectors.append([v / norm for v in raw])
        return vectors


class FakeSymbolStore:
    """Minimal in-memory SymbolStore test double for SearchFilters.symbol_kind tests."""

    def __init__(self, symbols: Sequence[Symbol]) -> None:
        self._by_id: dict[EntityId, Symbol] = {s.id: s for s in symbols}

    def save_many(self, symbols: Sequence[Symbol], imports: Sequence[ImportRef]) -> None:
        _ = imports
        for s in symbols:
            self._by_id[s.id] = s

    def get(self, snapshot_id: EntityId, symbol_id: EntityId) -> Symbol | None:
        _ = snapshot_id
        return self._by_id.get(symbol_id)

    def list_by_snapshot(
        self,
        snapshot_id: EntityId,
        file_id: EntityId | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Symbol], int]:
        _ = (snapshot_id, file_id)
        items = list(self._by_id.values())
        return items[offset : offset + limit], len(items)

    def list_imports_by_file(self, file_id: EntityId) -> list[ImportRef]:
        _ = file_id
        return []


class FakeGraphQuery:
    """Minimal GraphQuery test double supporting cycles and missing nodes/snapshots."""

    def __init__(self, graphs: dict[EntityId, GraphResult]) -> None:
        self._graphs = graphs

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        _ = (depth, kind)
        graph = self._graphs.get(snapshot_id)
        if graph is None:
            raise NotFoundError("Snapshot graph not found.")
        if node_id is None:
            return GraphResult(
                nodes=graph.nodes[:limit],
                edges=graph.edges[:limit],
                unresolved=graph.unresolved[:limit],
            )
        if not any(n.id == node_id for n in graph.nodes):
            return GraphResult()
        return self.get_neighbors(snapshot_id, node_id, depth=depth, kind=kind, limit=limit)

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        _ = (depth, kind)
        graph = self._graphs.get(snapshot_id)
        if graph is None:
            raise NotFoundError("Snapshot graph not found.")
        node_map = {n.id: n for n in graph.nodes}
        if node_id not in node_map:
            return GraphResult()

        neighbor_ids: list[EntityId] = []
        matching_edges: list[Edge] = []
        for edge in graph.edges:
            if edge.source_id == node_id and edge.target_id != node_id:
                neighbor_ids.append(edge.target_id)
                matching_edges.append(edge)
            elif edge.target_id == node_id and edge.source_id != node_id:
                neighbor_ids.append(edge.source_id)
                matching_edges.append(edge)

        unique_nodes = [node_map[nid] for nid in dict.fromkeys(neighbor_ids) if nid in node_map]
        return GraphResult(
            nodes=unique_nodes[:limit],
            edges=matching_edges[:limit],
            unresolved=[],
        )


def make_chunk(
    snapshot_id: EntityId,
    file_id: EntityId,
    path: str,
    start_line: int,
    end_line: int,
    text: str,
    *,
    symbol_id: EntityId | None = None,
) -> Chunk:
    return Chunk(
        id=new_entity_id(),
        snapshot_id=snapshot_id,
        file_id=file_id,
        path=path,
        start_line=start_line,
        end_line=end_line,
        text=text,
        symbol_id=symbol_id,
        content_hash=f"sha256:{hashlib.sha256(text.encode()).hexdigest()}",
    )


def make_source_file(snapshot_id: EntityId, path: str, language: str, content: str) -> SourceFile:
    return SourceFile(
        id=new_entity_id(),
        snapshot_id=snapshot_id,
        path=path,
        content=content,
        content_hash=f"sha256:{hashlib.sha256(content.encode()).hexdigest()}",
        language=language,
        line_count=len(content.splitlines()),
    )


def build_phase03_corpus() -> tuple[
    EntityId,
    list[SourceFile],
    list[Symbol],
    list[Chunk],
    GraphResult,
]:
    """Construct a small deterministic multi-file corpus with graph links and mixed queries."""
    snap_id = new_entity_id()

    f_auth = make_source_file(
        snap_id, "app/auth/session.py", "python", "def verify_session():\n pass\n"
    )
    f_helper = make_source_file(
        snap_id, "app/auth/crypto.py", "python", "def hmac_digest():\n pass\n"
    )
    f_http = make_source_file(
        snap_id, "app/net/http_client.py", "python", "class HTTP2Client:\n pass\n"
    )
    f_bill = make_source_file(
        snap_id, "app/billing/tax.py", "python", "def compute_tax():\n pass\n"
    )
    f_docs = make_source_file(
        snap_id, "docs/architecture.md", "markdown", "# Architecture overview\n"
    )

    sym_auth = Symbol(
        id=new_entity_id(),
        file_id=f_auth.id,
        qualified_name="app.auth.session.verify_session_token",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=6,
    )
    sym_helper = Symbol(
        id=new_entity_id(),
        file_id=f_helper.id,
        qualified_name="app.auth.crypto.compute_hmac_sig",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=5,
    )
    sym_http = Symbol(
        id=new_entity_id(),
        file_id=f_http.id,
        qualified_name="app.net.http_client.HTTP2Client",
        kind=SymbolKind.CLASS,
        start_line=1,
        end_line=8,
    )
    sym_bill = Symbol(
        id=new_entity_id(),
        file_id=f_bill.id,
        qualified_name="app.billing.tax.calculate_invoice_tax",
        kind=SymbolKind.FUNCTION,
        start_line=1,
        end_line=6,
    )

    c_auth = make_chunk(
        snap_id,
        f_auth.id,
        f_auth.path,
        1,
        6,
        "def verify_session_token(raw_cookie: str) -> bool:\n"
        "    # Validates login credential signature\n"
        "    return compute_hmac_sig(raw_cookie) != ''",
        symbol_id=sym_auth.id,
    )
    c_helper = make_chunk(
        snap_id,
        f_helper.id,
        f_helper.path,
        1,
        5,
        "def compute_hmac_sig(value: str) -> str:\n"
        "    return f'sig:{value}'",
        symbol_id=sym_helper.id,
    )
    c_http = make_chunk(
        snap_id,
        f_http.id,
        f_http.path,
        1,
        8,
        "class HTTP2Client:\n"
        "    def request_with_backoff(self) -> None:\n"
        "        # exponential retry on timeout\n"
        "        pass",
        symbol_id=sym_http.id,
    )
    c_bill = make_chunk(
        snap_id,
        f_bill.id,
        f_bill.path,
        1,
        6,
        "def calculate_invoice_tax(amount_cents: int) -> int:\n"
        "    # computes payment ledger tax\n"
        "    return amount_cents // 10",
        symbol_id=sym_bill.id,
    )
    c_docs = make_chunk(
        snap_id,
        f_docs.id,
        f_docs.path,
        1,
        2,
        "# System Architecture Overview\nPostgres migration and schema blueprint.",
        symbol_id=None,
    )

    # Graph linking verify_session_token <-> compute_hmac_sig (including a cycle edge)
    n_auth = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_id,
        file_id=f_auth.id,
        symbol_id=sym_auth.id,
        kind=GraphNodeKind.SYMBOL,
        label=sym_auth.qualified_name,
    )
    n_helper = GraphNode(
        id=new_entity_id(),
        snapshot_id=snap_id,
        file_id=f_helper.id,
        symbol_id=sym_helper.id,
        kind=GraphNodeKind.SYMBOL,
        label=sym_helper.qualified_name,
    )
    e1 = Edge(
        id=new_entity_id(),
        snapshot_id=snap_id,
        source_id=n_auth.id,
        target_id=n_helper.id,
        kind=EdgeKind.CALLS,
        confidence=1.0,
        evidence_file_id=f_auth.id,
        evidence_line=3,
    )
    e2 = Edge(
        id=new_entity_id(),
        snapshot_id=snap_id,
        source_id=n_helper.id,
        target_id=n_auth.id,
        kind=EdgeKind.CALLS,
        confidence=0.9,
        evidence_file_id=f_helper.id,
        evidence_line=2,
    )
    graph = GraphResult(nodes=[n_auth, n_helper], edges=[e1, e2], unresolved=[])

    return (
        snap_id,
        [f_auth, f_helper, f_http, f_bill, f_docs],
        [sym_auth, sym_helper, sym_http, sym_bill],
        [c_auth, c_helper, c_http, c_bill, c_docs],
        graph,
    )
