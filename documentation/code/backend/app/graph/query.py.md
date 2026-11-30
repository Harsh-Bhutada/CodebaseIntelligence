# `backend/app/graph/query.py`

## Purpose
Implements the frozen `GraphQuery` protocol (`NetworkXGraphQuery`) using `networkx.MultiDiGraph` for deterministic, cycle-safe, bounded graph and neighborhood queries.

## Classes & Semantics
- `NetworkXGraphQuery(graphs=None)`:
  - `register_graph(snapshot_id, graph_result)`: Indexes nodes and multi-edges for a snapshot.
  - `get_graph(snapshot_id, node_id=None, depth=1, kind=None, limit=200) -> GraphResult`:
    - Raises `InvalidInputError` if `depth < 0` or `limit < 1`, and `NotFoundError` if `snapshot_id` is unknown.
    - Returns empty `GraphResult` if `node_id` is absent from the snapshot graph; otherwise performs sorted BFS over incoming and outgoing edges matching `kind` up to `depth` and `limit`.
  - `get_neighbors(snapshot_id, node_id, depth=1, kind=None, limit=50) -> GraphResult`:
    - Returns strictly neighbor nodes (excluding `node_id`) and connecting edges; returns a valid empty `GraphResult` for isolated or absent nodes so retrieval expansion degrades gracefully.

## Testing & Complexity
- BFS traversal runs in $O(V + E)$ bounded by `depth` and `limit`, using a `visited` set so cyclic graphs terminate safely.
- Tested in `backend/tests/unit/test_static_graph.py`.

## Interview Questions & Answers
1. **Why use `networkx.MultiDiGraph` instead of `nx.DiGraph`?**
   Two nodes can legitimately share multiple edge kinds (e.g., `DEFINES` and `CALLS`, or multiple calls on different evidence lines); `MultiDiGraph` preserves all distinct edges without overwriting attributes.
