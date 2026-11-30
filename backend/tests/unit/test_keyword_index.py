"""
Purpose:
    Verify code-aware tokenization and InMemoryBM25KeywordIndex mathematical
    accuracy, snapshot isolation, empty/edge handling, and deterministic ranking.

Coverage:
    - Code-aware tokenization (snake_case, camelCase, PascalCase, digit transitions).
    - Exact Okapi BM25 mathematical verification against hand-calculated expected scores.
    - Parameter validation (k1 >= 0, 0 <= b <= 1, limit >= 1).
    - Empty corpus, empty query, zero-length punctuation chunks, and unknown terms.
    - Snapshot isolation and delete_snapshot cleanup.
    - Deterministic tie-breaking by (path, start_line, end_line, id).

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_keyword_index.py -v

Expected Results:
    All tests pass with exit code 0 offline.
"""

from __future__ import annotations

import math

import pytest

from app.contracts.models import RetrievalMethod, new_entity_id
from app.contracts.protocols import KeywordIndex
from app.core.errors import InvalidInputError
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.tokenizer import tokenize_code
from tests.fixtures.phase03_retrieval_corpus import make_chunk


def test_code_aware_tokenizer_preserves_identifiers_and_decomposes() -> None:
    tokens_snake = tokenize_code("verify_session_token")
    assert tokens_snake == ["verify_session_token", "verify", "session", "token"]

    tokens_pascal = tokenize_code("HTTP2Client")
    assert tokens_pascal == ["http2client", "http", "2", "client"]

    assert tokenize_code("___") == []
    assert tokenize_code("alpha") == ["alpha"]


def test_bm25_matches_independently_calculated_score() -> None:
    snap_id = new_entity_id()
    f1 = new_entity_id()
    f2 = new_entity_id()

    # Disable subtokens and path indexing so token counts are exact for manual math verification.
    index = InMemoryBM25KeywordIndex(k1=1.5, b=0.75, include_subtokens=False, include_path=False)
    assert isinstance(index, KeywordIndex)

    c1 = make_chunk(snap_id, f1, "a.py", 1, 1, "alpha beta alpha")  # len=3, tf(alpha)=2
    c2 = make_chunk(snap_id, f2, "b.py", 1, 1, "gamma delta")  # len=2, tf(alpha)=0
    index.index_chunks(snap_id, [c1, c2])

    hits = index.search(snap_id, "alpha", limit=5)
    assert len(hits) == 1
    assert hits[0].chunk.id == c1.id
    assert hits[0].retrieval_method == RetrievalMethod.KEYWORD

    # Hand calculation: N=2, df=1, avgdl=(3+2)/2=2.5, dl=3, tf=2, k1=1.5, b=0.75
    expected_idf = math.log(1.0 + (2 - 1 + 0.5) / (1 + 0.5))
    norm = 1.0 - 0.75 + 0.75 * (3 / 2.5)
    expected_score = expected_idf * ((2 * (1.5 + 1.0)) / (2 + 1.5 * norm))
    assert hits[0].score == pytest.approx(expected_score, rel=1e-9)


def test_bm25_exact_identifier_ranks_above_partial_matches_and_ties_are_deterministic() -> None:
    snap_id = new_entity_id()
    index = InMemoryBM25KeywordIndex()

    c_partial = make_chunk(
        snap_id,
        new_entity_id(),
        "z_other.py",
        1,
        2,
        "def verify():\n    return token",
    )
    c_exact = make_chunk(
        snap_id,
        new_entity_id(),
        "auth.py",
        1,
        2,
        "def verify_session_token():\n    return True",
    )
    index.index_chunks(snap_id, [c_partial, c_exact])

    hits = index.search(snap_id, "verify_session_token", limit=5)
    assert hits[0].chunk.id == c_exact.id

    # Deterministic tie-breaking: identical scores sort by (path, start_line, end_line, id)
    snap_ties = new_entity_id()
    c_b = make_chunk(snap_ties, new_entity_id(), "b.py", 1, 1, "token")
    c_a = make_chunk(snap_ties, new_entity_id(), "a.py", 1, 1, "token")
    index.index_chunks(snap_ties, [c_b, c_a])
    tie_hits = index.search(snap_ties, "token", limit=5)
    assert [h.chunk.path for h in tie_hits] == ["a.py", "b.py"]


def test_bm25_validation_empty_edge_cases_and_snapshot_isolation() -> None:
    with pytest.raises(InvalidInputError):
        InMemoryBM25KeywordIndex(k1=-0.1)
    with pytest.raises(InvalidInputError):
        InMemoryBM25KeywordIndex(b=1.2)

    index = InMemoryBM25KeywordIndex()
    snap_a = new_entity_id()
    snap_b = new_entity_id()

    with pytest.raises(InvalidInputError):
        index.search(snap_a, "auth", limit=0)

    assert index.search(snap_a, "auth", limit=5) == []

    c_punct = make_chunk(snap_a, new_entity_id(), "punct.py", 1, 1, "...")
    c_a = make_chunk(snap_a, new_entity_id(), "a.py", 1, 1, "session_token")
    c_b = make_chunk(snap_b, new_entity_id(), "b.py", 1, 1, "invoice_total")

    with pytest.raises(InvalidInputError):
        index.index_chunks(snap_a, [c_b])

    index.index_chunks(snap_a, [c_punct, c_a])
    index.index_chunks(snap_b, [c_b])

    assert index.search(snap_a, "", limit=5) == []
    assert index.search(snap_a, "nonexistent_symbol", limit=5) == []
    assert index.search(snap_a, "invoice_total", limit=5) == []
    assert len(index.search(snap_a, "session_token", limit=5)) == 1

    index.delete_snapshot(snap_a)
    assert index.search(snap_a, "session_token", limit=5) == []
    assert len(index.search(snap_b, "invoice_total", limit=5)) == 1
