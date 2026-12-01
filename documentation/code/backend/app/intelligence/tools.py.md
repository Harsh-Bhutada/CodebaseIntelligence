# `backend/app/intelligence/tools.py`

## Purpose
Implements the frozen `AllowedToolName` read-only tool registry (`SnapshotToolRegistry`), strict Pydantic `extra="forbid"` argument validation, bounded JSON payload serialization, and `ObservedSpanTracker` line-interval enforcement for citation integrity.

## Crucial Classes & Methods
- `ObservedSpanTracker`: records merged inclusive `[shown_start_line, shown_end_line]` intervals actually serialized to the LLM per `chunk_id`. `is_span_observed(chunk_id, start_line, end_line)` rejects citations referencing lines cut off by excerpt truncation.
- `_serialize_bounded_json`: shrinks structured item/line counts *before* calling `json.dumps(...)`, guaranteeing outputs never exceed `max_tool_response_chars` and always return syntactically valid JSON with `truncated: true`.
- `SnapshotToolRegistry`: exposes `search_code`, `get_file`, `get_symbol`, `get_dependencies`, `get_call_graph`, and `get_module_summary`. Injects `snapshot_id` server-side on every call, handles `INVALID_TOOL_ARGUMENTS_KEY` deterministically, validates cross-snapshot IDs cleanly (`file_not_found_in_snapshot`, `symbol_not_found_in_snapshot`), and enforces depth/limit bounds (`depth <= 3`, `limit <= 50`, `MAX_FILE_TOOL_LINES=120`).

## Security & Complexity
- Read-only protocol adapters (`Retriever`, `FileStore`, `SymbolStore`, `GraphQuery`, `ChunkStore`, `SummaryStore`); zero shell, SQL, filesystem traversal, network, or mutation access.
- Tool serialization bounding runs in $O(\log K)$ or bounded linear item drops with guaranteed shrinking termination.

## Interview Questions & Answers
1. **Why track exact shown line spans in `ObservedSpanTracker` instead of authorizing the whole `Chunk.id`?**
   When a large chunk is truncated for response size limits, authorizing the full chunk range would let a hallucinated citation reference lines the model never actually saw.
2. **Why shrink lists before `json.dumps` instead of slicing the serialized string `s[:4000]`?**
   Slicing raw JSON strings produces malformed JSON that breaks downstream clients and hides which items were omitted (`truncated` metadata + accurate `ObservedSpanTracker` intervals).
