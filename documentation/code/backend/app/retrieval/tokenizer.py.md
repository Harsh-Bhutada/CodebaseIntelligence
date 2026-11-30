# `backend/app/retrieval/tokenizer.py`

## Purpose
Provides deterministic, code-aware tokenization (`tokenize_code`, `tokenize_chunk_document`) preserving complete identifiers while decomposing `snake_case`, `camelCase`, `PascalCase`, and letter-digit transitions.

## Functions & Logic
- `tokenize_code(text: str, *, include_subtokens: bool = True) -> list[str]`:
  - Matches `[A-Za-z_][A-Za-z0-9_]*|[0-9]+`, ignoring pure underscore runs.
  - Always emits the lowercase full identifier (preserving high-IDF exact matches like `verify_session_token` or `http2client`).
  - When `include_subtokens=True`, splits on `_` and camelCase/digit transitions (`HTTP2Client` -> `http`, `2`, `client`) without lossy stemming.
- `tokenize_chunk_document(chunk: Chunk, *, include_subtokens=True, include_path=True) -> list[str]`:
  - Prepends `chunk.path` so module/file names participate in lexical matching.

## Complexity & Limitations
- Time/space complexity: $O(L)$ where $L$ is document character length.
- Limitation: Purely lexical; does not understand type synonyms or cross-language aliases (handled by the vector branch in `HybridRetriever`).
- Tested in `backend/tests/unit/test_keyword_index.py`.

## Interview Questions & Answers
1. **Why emit BOTH the full identifier and its sub-tokens instead of only sub-tokens?**
   Keeping the full identifier gives exact symbol queries a rare, high-IDF match that outranks files merely mentioning the individual words separately, while sub-tokens still allow partial camelCase/snake_case queries to match.
2. **Why avoid Porter/Snowball stemming on source code?**
   Aggressive natural-language stemmers conflate distinct API identifiers unpredictably and corrupt exact identifier lookups.
