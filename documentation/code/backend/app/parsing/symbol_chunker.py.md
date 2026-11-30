# `backend/app/parsing/symbol_chunker.py`

## Purpose
Implements the frozen `Chunker` protocol (`SymbolAwareChunker`) aligning chunks to AST symbol boundaries plus uncovered top-level spans while respecting embedding token/character budgets.

## Classes & Methods
- `SymbolAwareChunker(max_chunk_lines=80, overlap_lines=20, max_chunk_chars=1500)`:
  - `chunk(file, parse_result=None) -> list[Chunk]`:
    - Empty/whitespace files return `[]`.
    - Falls back to `BaselineLineChunker` for non-Python files, missing `parse_result`, empty symbols, or syntax-error diagnostics.
    - Keeps compact functions/classes as single symbol-tagged chunks (`symbol_id=sym.id`).
    - Splits oversized `CLASS` symbols into method chunks (`symbol_id=child.id`) plus class header/attribute spans (`symbol_id=class_sym.id`), and splits oversized functions into overlapping bounded windows preserving `symbol_id`.
    - Covers remaining top-level intervals (imports, constants, docstrings, `__main__`) with `symbol_id=None`, deduplicating and sorting deterministically.

## Design Rationale & Testing
- Keeps `BaselineLineChunker` intact in `app/parsing/chunker.py` for fallback and Phase 10 evaluation comparison; production pipeline wiring happens in Phase 04.
- Tested in `backend/tests/unit/test_symbol_chunker.py`.

## Interview Questions & Answers
1. **How does `SymbolAwareChunker` avoid losing imports and module constants?**
   After emitting symbol-owned ranges, `_uncovered_intervals` computes every uncovered line gap outside top-level symbols and emits bounded chunks with `symbol_id=None`.
