"""Code-aware deterministic tokenizer preserving identifiers and sub-token parts."""

from __future__ import annotations

import re

from app.contracts.models import Chunk

_WORD_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
_SUBTOKEN_PATTERN = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|$|[0-9])|[A-Z]?[a-z]+|[0-9]+|[A-Z]+"
)


def tokenize_code(text: str, *, include_subtokens: bool = True) -> list[str]:
    """Tokenize source code or query text while preserving complete identifiers.

    Splits identifiers on underscores and camelCase/PascalCase/digit boundaries
    when ``include_subtokens`` is enabled, without applying lossy stemming.
    """
    if not text:
        return []

    tokens: list[str] = []
    for match in _WORD_PATTERN.finditer(text):
        raw = match.group(0)
        stripped = raw.strip("_")
        if not stripped:
            continue

        full_lower = raw.lower()
        tokens.append(full_lower)

        if not include_subtokens:
            continue

        subparts: list[str] = []
        for segment in stripped.split("_"):
            if not segment:
                continue
            parts = _SUBTOKEN_PATTERN.findall(segment)
            if parts:
                subparts.extend(p.lower() for p in parts if p)
            else:
                subparts.append(segment.lower())

        # Emit sub-tokens only if decomposition produced additional distinct parts.
        if len(subparts) > 1 or (len(subparts) == 1 and subparts[0] != full_lower):
            tokens.extend(subparts)

    return tokens


def tokenize_chunk_document(
    chunk: Chunk,
    *,
    include_subtokens: bool = True,
    include_path: bool = True,
) -> list[str]:
    """Tokenize a Chunk consistently for BM25 indexing and lexical reranking."""
    document_text = f"{chunk.path}\n{chunk.text}" if include_path else chunk.text
    return tokenize_code(document_text, include_subtokens=include_subtokens)
