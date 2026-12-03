"""
Purpose:
    Verify LocalSentenceTransformerEmbedder validation and ChromaVectorIndex snapshot
    isolation, metadata compatibility checks, deletion, and empty-index handling
    completely offline using a deterministic fake model and isolated Chroma clients.

Coverage:
    - Embedder initialization dimension mismatch rejection and token-limit check.
    - ChromaVectorIndex upsert, cosine similarity search, and strict snapshot_id isolation.
    - Rejection of incompatible EmbeddingConfigMetadata (model/dimension change requires reindex).
    - Snapshot deletion removes vectors cleanly; empty search returns [].

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with chromadb installed.

Working Directory:
    <repo-root>/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_vector_retrieval.py -v

Expected Results:
    All tests pass with exit code 0 offline without downloading HuggingFace models.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import chromadb
import pytest

from app.contracts.models import Chunk, EmbeddingConfigMetadata, new_entity_id
from app.core.errors import InvalidInputError
from app.retrieval.embedder import LocalSentenceTransformerEmbedder
from app.retrieval.vector_index import ChromaVectorIndex


class _FakeTokenizer:
    def encode(
        self, text: str, add_special_tokens: bool = True, truncation: bool = False
    ) -> list[int]:
        _ = (add_special_tokens, truncation)
        return list(range(len(text.split()) + 2))


class _FakeSentenceModel:
    def __init__(self, dim: int = 384, max_seq_length: int = 512) -> None:
        self._dim = dim
        self.max_seq_length = max_seq_length
        self.tokenizer = _FakeTokenizer()

    def get_sentence_embedding_dimension(self) -> int:
        return self._dim

    def encode(
        self,
        texts: list[str],
        *,
        normalize_embeddings: bool = True,
        convert_to_numpy: bool = True,
        show_progress_bar: bool = False,
    ) -> list[list[float]]:
        _ = (convert_to_numpy, show_progress_bar)
        rows: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self._dim
            vec[0] = 1.0 if "auth" in text.lower() else 0.1
            vec[1] = 1.0 if "billing" in text.lower() else 0.1
            if normalize_embeddings:
                norm = math.sqrt(sum(v * v for v in vec)) or 1.0
                vec = [v / norm for v in vec]
            rows.append(vec)
        return rows


def _make_fake_embedder(
    dim: int = 384, expected_dim: int = 384
) -> LocalSentenceTransformerEmbedder:
    return LocalSentenceTransformerEmbedder(
        model_name="BAAI/bge-small-en-v1.5",
        expected_dimension=expected_dim,
        model_loader=lambda *_args, **_kwargs: _FakeSentenceModel(dim=dim),
    )


def _make_chunk(snapshot_id: str, path: str, text: str) -> Chunk:
    return Chunk(
        id=new_entity_id(),
        snapshot_id=snapshot_id,
        file_id=new_entity_id(),
        path=path,
        start_line=1,
        end_line=2,
        text=text,
        symbol_id=None,
        content_hash=f"sha256:{hash(text)}",
    )


def test_embedder_validates_dimension_and_token_limits() -> None:
    with pytest.raises(InvalidInputError):
        _make_fake_embedder(dim=768, expected_dim=384)

    embedder = LocalSentenceTransformerEmbedder(
        model_name="BAAI/bge-small-en-v1.5",
        expected_dimension=384,
        max_input_tokens=5,
        model_loader=lambda *_a, **_kw: _FakeSentenceModel(dim=384, max_seq_length=5),
    )
    assert embedder.max_input_tokens == 5
    assert embedder.count_tokens("one two three") == 5
    with pytest.raises(InvalidInputError):
        embedder.embed(["one two three four five six"])


def test_chroma_snapshot_isolation_and_delete(tmp_path: Path) -> None:
    embedder = _make_fake_embedder()
    meta = embedder.metadata()
    index = ChromaVectorIndex(persist_dir=tmp_path / "chroma", collection_name="test_iso")

    snap_a = new_entity_id()
    snap_b = new_entity_id()

    chunk_a = _make_chunk(snap_a, "app/auth.py", "def verify_auth_token(): pass")
    chunk_b = _make_chunk(snap_b, "app/billing.py", "def compute_billing_invoice(): pass")

    assert index.search(snap_a, embedder.embed(["auth"])[0], limit=5) == []

    index.upsert([chunk_a], embedder.embed([chunk_a.text]), meta)
    index.upsert([chunk_b], embedder.embed([chunk_b.text]), meta)

    hits_a = index.search(snap_a, embedder.embed(["billing"])[0], limit=5)
    assert len(hits_a) == 1
    assert hits_a[0].chunk.snapshot_id == snap_a
    assert hits_a[0].chunk.path == "app/auth.py"

    index.delete_snapshot(snap_a)
    assert index.search(snap_a, embedder.embed(["auth"])[0], limit=5) == []
    assert len(index.search(snap_b, embedder.embed(["billing"])[0], limit=5)) == 1


def test_chroma_rejects_incompatible_embedding_config() -> None:
    client: Any = chromadb.EphemeralClient()
    index = ChromaVectorIndex(client=client, collection_name="test_cfg_mismatch")

    snap = new_entity_id()
    chunk = _make_chunk(snap, "app/a.py", "def a(): pass")
    cfg_a = EmbeddingConfigMetadata(model="BAAI/bge-small-en-v1.5", dimension=4, normalize=True)
    cfg_b = EmbeddingConfigMetadata(model="other/model", dimension=4, normalize=True)

    index.upsert([chunk], [[1.0, 0.0, 0.0, 0.0]], cfg_a)
    with pytest.raises(InvalidInputError):
        index.upsert([chunk], [[1.0, 0.0, 0.0, 0.0]], cfg_b)
