"""Bounded graph neighbor expansion reusing Phase 02 GraphQuery contracts."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.contracts.models import Chunk, EntityId, GraphNode, RetrievalMethod, SearchHit
from app.contracts.protocols import ChunkStore, GraphQuery
from app.core.errors import InvalidInputError, NotFoundError


class GraphContextExpander:
    """Expands top direct retrieval hits with bounded 1-hop graph neighbors."""

    def __init__(
        self,
        *,
        graph_query: GraphQuery | None = None,
        chunk_store: ChunkStore | None = None,
        depth: int = 1,
        max_seeds: int = 3,
        max_neighbors: int = 5,
        max_expanded_hits: int = 4,
        expansion_decay: float = 0.5,
    ) -> None:
        if depth < 0:
            raise InvalidInputError("Graph expansion depth must be >= 0.")
        if max_seeds < 1:
            raise InvalidInputError("max_seeds must be >= 1.")
        if max_neighbors < 1:
            raise InvalidInputError("max_neighbors must be >= 1.")
        if max_expanded_hits < 0:
            raise InvalidInputError("max_expanded_hits must be >= 0.")
        if not (0.0 < expansion_decay < 1.0):
            raise InvalidInputError("expansion_decay must satisfy 0.0 < expansion_decay < 1.0.")

        self._graph_query = graph_query
        self._chunk_store = chunk_store
        self._depth = depth
        self._max_seeds = max_seeds
        self._max_neighbors = max_neighbors
        self._max_expanded_hits = max_expanded_hits
        self._expansion_decay = expansion_decay

    def expand(
        self,
        snapshot_id: EntityId,
        seed_hits: Sequence[SearchHit],
        *,
        existing_chunk_ids: set[EntityId],
        filter_fn: Callable[[Chunk], bool] | None = None,
    ) -> list[SearchHit]:
        """Return bounded, filtered, cycle-safe neighbor SearchHits below seed scores."""
        if (
            self._graph_query is None
            or self._chunk_store is None
            or self._max_expanded_hits == 0
            or not seed_hits
        ):
            return []

        try:
            graph = self._graph_query.get_graph(snapshot_id, node_id=None, depth=1, limit=5000)
        except NotFoundError:
            return []

        if not graph.nodes:
            return []

        node_by_symbol_id: dict[str, GraphNode] = {}
        file_node_by_file_id: dict[str, GraphNode] = {}
        for node in graph.nodes:
            if node.snapshot_id != snapshot_id:
                continue
            if node.symbol_id is not None:
                node_by_symbol_id[node.symbol_id] = node
            elif node.file_id is not None:
                file_node_by_file_id[node.file_id] = node

        top_direct_score = max(hit.score for hit in seed_hits)
        score_cap = top_direct_score * self._expansion_decay
        seen_chunk_ids = set(existing_chunk_ids)
        seen_seed_nodes: set[str] = set()
        expanded: list[SearchHit] = []
        seeds_used = 0

        for seed in seed_hits:
            if seeds_used >= self._max_seeds or len(expanded) >= self._max_expanded_hits:
                break

            seed_node = (
                node_by_symbol_id.get(seed.chunk.symbol_id)
                if seed.chunk.symbol_id is not None
                else None
            ) or file_node_by_file_id.get(seed.chunk.file_id)

            if seed_node is None or seed_node.id in seen_seed_nodes:
                continue

            seen_seed_nodes.add(seed_node.id)
            seeds_used += 1

            neighbors = self._graph_query.get_neighbors(
                snapshot_id,
                seed_node.id,
                depth=self._depth,
                limit=self._max_neighbors,
            )
            candidate_score = min(seed.score * self._expansion_decay, score_cap)

            for nbr in neighbors.nodes:
                if len(expanded) >= self._max_expanded_hits:
                    break
                if nbr.snapshot_id != snapshot_id or nbr.file_id is None:
                    continue

                file_chunks = self._chunk_store.list_by_snapshot(snapshot_id, file_id=nbr.file_id)
                if nbr.symbol_id is not None:
                    matching_chunks = [c for c in file_chunks if c.symbol_id == nbr.symbol_id]
                else:
                    matching_chunks = list(file_chunks)

                matching_chunks.sort(key=lambda c: (c.start_line, c.end_line, c.id))
                for cand in matching_chunks:
                    if len(expanded) >= self._max_expanded_hits:
                        break
                    if cand.snapshot_id != snapshot_id or cand.id in seen_chunk_ids:
                        continue
                    if filter_fn is not None and not filter_fn(cand):
                        continue

                    seen_chunk_ids.add(cand.id)
                    expanded.append(
                        SearchHit(
                            chunk=cand,
                            score=candidate_score,
                            retrieval_method=RetrievalMethod.GRAPH_EXPANSION,
                        )
                    )

        expanded.sort(
            key=lambda h: (
                -round(h.score, 12),
                h.chunk.path,
                h.chunk.start_line,
                h.chunk.end_line,
                h.chunk.id,
            )
        )
        return expanded
