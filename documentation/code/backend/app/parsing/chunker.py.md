# `backend/app/parsing/chunker.py`

## Purpose
Implements the frozen `Chunker` protocol using overlapping line windows (`chunk_lines=80`, `overlap_lines=20`) while avoiding silent embedder token truncation and redundant trailing chunks.

## Classes & Functions
- `_deterministic_chunk_id(...) -> str`: Generates deterministic UUIDv5 chunk IDs from `(snapshot_id, file_id, start_line, end_line, part_index)`.
- `_hash_text(text: str) -> str`: SHA-256 hex digest with `sha256:` prefix.
- `BaselineLineChunker`:
  - Validates `chunk_lines > 0`, `0 <= overlap_lines < chunk_lines`, `max_chunk_chars >= 100`.
  - `chunk(file: SourceFile, parse_result: ParseResult | None = None) -> list[Chunk]`:
    - Empty or whitespace-only files return `[]`.
    - Fits each window within `max_chunk_chars` (`1500` chars default) so chunks stay comfortably within `BAAI/bge-small-en-v1.5`'s 512-token limit without silent truncation.
    - If a single line exceeds `max_chunk_chars`, splits that line into bounded character slices on `[line_num, line_num]`.
    - Stops immediately once `end_idx >= total_lines` to avoid emitting redundant trailing chunks.

## Design Rationale & Phase 02 Transition
- Preserves the exact `Chunker.chunk(file, parse_result=None)` signature so Phase 02 can introduce AST-aware chunking cleanly without modifying consumers.
- Tested in `backend/tests/unit/test_baseline_chunker.py`.

## Interview Questions & Answers
1. **How does `BaselineLineChunker` avoid silent truncation by the embedding model?**
   It enforces a conservative `max_chunk_chars` budget per window and splits oversized single lines into bounded segments rather than letting the tokenizer silently drop trailing tokens past 512 tokens.
2. **Why break when `end_idx >= total_lines`?**
   If the current window already reaches the final line of the file, advancing by `chunk_lines - overlap_lines` would produce a smaller tail chunk whose lines are already 100% covered by the previous chunk.
