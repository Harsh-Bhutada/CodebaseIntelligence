"""NetworkX-backed bounded graph query adapter implementing the frozen GraphQuery protocol."""

from __future__ import annotations

from collections import deque

import networkx as nx

from app.contracts.models import (
    Edge,
    EdgeKind,
    EntityId,
    GraphNode,
    GraphResult,
    UnresolvedReference,
)
from app.core.errors import InvalidInputError, NotFoundError


class _IndexedSnapshotGraph:
    """In-memory NetworkX MultiDiGraph index for a single snapshot's GraphResult."""

    def __init__(self, graph_result: GraphResult) -> None:
        self.nodes_by_id: dict[EntityId, GraphNode] = {n.id: n for n in graph_result.nodes}
        self.edges: list[Edge] = list(graph_result.edges)
        self.unresolved: list[UnresolvedReference] = list(graph_result.unresolved)
        self.nx_graph: nx.MultiDiGraph = nx.MultiDiGraph()

        for node in graph_result.nodes:
            self.nx_graph.add_node(node.id)
        for edge in graph_result.edges:
            if edge.source_id in self.nodes_by_id and edge.target_id in self.nodes_by_id:
                self.nx_graph.add_edge(
                    edge.source_id,
                    edge.target_id,
                    key=edge.id,
                    kind=edge.kind,
                    edge=edge,
                )


class NetworkXGraphQuery:
    """Deterministic, bounded read-only GraphQuery service backed by NetworkX."""

    def __init__(self, graphs: dict[EntityId, GraphResult] | None = None) -> None:
        self._snapshots: dict[EntityId, _IndexedSnapshotGraph] = {}
        if graphs:
            for snapshot_id, result in graphs.items():
                self.register_graph(snapshot_id, result)

    def register_graph(self, snapshot_id: EntityId, graph_result: GraphResult) -> None:
        """Index or replace a snapshot's GraphResult for bounded queries."""
        self._snapshots[snapshot_id] = _IndexedSnapshotGraph(graph_result)

    def _get_indexed(self, snapshot_id: EntityId) -> _IndexedSnapshotGraph:
        indexed = self._snapshots.get(snapshot_id)
        if indexed is None:
            raise NotFoundError(
                "Graph for snapshot_id was not found.",
                details={"snapshot_id": snapshot_id},
            )
        return indexed

    @staticmethod
    def _validate_params(depth: int, limit: int) -> None:
        if depth < 0:
            raise InvalidInputError("Graph traversal depth must be >= 0.")
        if limit < 1:
            raise InvalidInputError("Graph query limit must be >= 1.")

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        """Return full or node-centered bounded GraphResult within snapshot_id."""
        self._validate_params(depth, limit)
        indexed = self._get_indexed(snapshot_id)

        if node_id is None:
            filtered_edges = [
                e for e in indexed.edges if kind is None or e.kind == kind
            ]
            selected_nodes = sorted(
                indexed.nodes_by_id.values(), key=lambda n: (n.kind.value, n.label, n.id)
            )[:limit]
            selected_ids = {n.id for n in selected_nodes}
            bounded_edges = [
                e
                for e in filtered_edges
                if e.source_id in selected_ids and e.target_id in selected_ids
            ][:limit]
            filtered_unresolved = [
                u for u in indexed.unresolved if kind is None or u.kind == kind
            ][:limit]
            return GraphResult(
                nodes=selected_nodes,
                edges=bounded_edges,
                unresolved=filtered_unresolved,
            )

        if node_id not in indexed.nodes_by_id:
            return GraphResult(nodes=[], edges=[], unresolved=[])

        visited_ids = self._bfs_nodes(indexed, node_id, depth=depth, kind=kind, limit=limit)
        return self._build_subgraph(
            indexed,
            included_node_ids=visited_ids,
            allowed_edge_endpoints=set(visited_ids),
            kind=kind,
            limit=limit,
        )

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        """Return strictly neighboring nodes and connecting edges within depth hops."""
        self._validate_params(depth, limit)
        indexed = self._get_indexed(snapshot_id)

        if node_id not in indexed.nodes_by_id:
            return GraphResult(nodes=[], edges=[], unresolved=[])

        visited_ids = self._bfs_nodes(
            indexed, node_id, depth=depth, kind=kind, limit=limit + 1
        )
        neighbor_ids = [nid for nid in visited_ids if nid != node_id][:limit]
        if not neighbor_ids:
            return GraphResult(nodes=[], edges=[], unresolved=[])

        endpoint_ids = set(neighbor_ids) | {node_id}
        return self._build_subgraph(
            indexed,
            included_node_ids=neighbor_ids,
            allowed_edge_endpoints=endpoint_ids,
            kind=kind,
            limit=limit,
        )

    def _bfs_nodes(
        self,
        indexed: _IndexedSnapshotGraph,
        start_id: EntityId,
        *,
        depth: int,
        kind: EdgeKind | None,
        limit: int,
    ) -> list[EntityId]:
        """Deterministic BFS over MultiDiGraph (incoming and outgoing edges), cycle-safe."""
        visited: set[EntityId] = {start_id}
        ordered: list[EntityId] = [start_id]
        queue: deque[tuple[EntityId, int]] = deque([(start_id, 0)])
        g = indexed.nx_graph

        while queue and len(ordered) < limit:
            current_id, current_depth = queue.popleft()
            if current_depth >= depth:
                continue

            candidate_neighbors: set[EntityId] = set()
            for _, nbr, data in g.out_edges(current_id, data=True):
                if kind is None or data.get("kind") == kind:
                    candidate_neighbors.add(nbr)
            for src, _, data in g.in_edges(current_id, data=True):
                if kind is None or data.get("kind") == kind:
                    candidate_neighbors.add(src)

            for nbr_id in sorted(
                candidate_neighbors,
                key=lambda nid: (
                    indexed.nodes_by_id[nid].kind.value,
                    indexed.nodes_by_id[nid].label,
                    nid,
                ),
            ):
                if nbr_id in visited:
                    continue
                visited.add(nbr_id)
                ordered.append(nbr_id)
                if len(ordered) >= limit:
                    break
                queue.append((nbr_id, current_depth + 1))

        return ordered

    def _build_subgraph(
        self,
        indexed: _IndexedSnapshotGraph,
        *,
        included_node_ids: list[EntityId],
        allowed_edge_endpoints: set[EntityId],
        kind: EdgeKind | None,
        limit: int,
    ) -> GraphResult:
        nodes = sorted(
            [indexed.nodes_by_id[nid] for nid in included_node_ids],
            key=lambda n: (n.kind.value, n.label, n.id),
        )
        edges = sorted(
            [
                e
                for e in indexed.edges
                if (kind is None or e.kind == kind)
                and e.source_id in allowed_edge_endpoints
                and e.target_id in allowed_edge_endpoints
            ],
            key=lambda e: (
                e.kind.value,
                e.source_id,
                e.target_id,
                e.evidence_file_id,
                e.evidence_line,
            ),
        )[:limit]
        return GraphResult(nodes=nodes, edges=edges, unresolved=[])
