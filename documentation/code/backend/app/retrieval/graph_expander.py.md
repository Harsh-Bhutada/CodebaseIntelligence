# `backend/app/retrieval/graph_expander.py`

## Purpose
Implements bounded, cycle-safe 1-hop graph neighbor expansion (`GraphContextExpander`) reusing Phase 02's frozen `GraphQuery` and `ChunkStore` protocols.

## Algorithm & Score-Decay Strategy
1. Fetches snapshot graph nodes via `graph_query.get_graph(snapshot_id)` (gracefully returns `[]` on `NotFoundError` without suppressing unexpected storage errors).
2. Resolves top `max_seeds` (`3`) direct retrieval hits to `SYMBOL` nodes (preferred) or `FILE` nodes.
3. Calls `graph_query.get_neighbors(snapshot_id, seed_node.id, depth=depth, limit=max_neighbors)` (`depth=1`, `max_neighbors=5`).
4. Resolves neighbor nodes to chunks in `chunk_store`, skipping duplicates (`existing_chunk_ids`) and rejecting any chunk failing `filter_fn`.
5. Assigns score `min(seed.score * expansion_decay, top_direct_score * expansion_decay)` (`expansion_decay=0.5`) with `RetrievalMethod.GRAPH_EXPANSION`, capped at `max_expanded_hits` (`4`).

## Design Rationale & Testing
- Capping expanded scores by `top_direct_score * expansion_decay` ensures indirect graph neighbors provide helpful context without displacing strong direct semantic/keyword matches.
- Tested in `backend/tests/unit/test_hybrid_retrieval.py`.

## Interview Questions & Answers
1. **How does `GraphContextExpander` handle missing graph data or cyclic graphs?**
   `NotFoundError` from `GraphQuery` degrades gracefully to `[]`; cycles are prevented by tracking `seen_seed_nodes` and `seen_chunk_ids` alongside `NetworkXGraphQuery`'s cycle-safe BFS.
