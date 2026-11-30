"""Snapshot-isolated Chroma vector index implementing the frozen VectorIndex protocol."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.contracts.models import (
    Chunk,
    EmbeddingConfigMetadata,
    EntityId,
    RetrievalMethod,
    SearchHit,
)
from app.core.errors import InvalidInputError


class ChromaVectorIndex:
    """Derived Chroma vector index enforcing snapshot isolation and embedding compatibility."""

    def __init__(
        self,
        *,
        persist_dir: str | Path | None = None,
        collection_name: str = "codeintel_chunks",
        client: Any | None = None,
    ) -> None:
        if client is not None:
            self._client = client
        elif persist_dir is not None:
            import chromadb

            path_obj = Path(persist_dir)
            path_obj.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(path_obj))
        else:
            import chromadb

            self._client = chromadb.EphemeralClient()

        self._collection_name = collection_name
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        self._snapshot_configs: dict[str, EmbeddingConfigMetadata] = {}
        self._index_config: EmbeddingConfigMetadata | None = self._load_persisted_config()

    def _load_persisted_config(self) -> EmbeddingConfigMetadata | None:
        meta = getattr(self._collection, "metadata", None) or {}
        if "embedding_model" in meta and "embedding_dimension" in meta:
            return EmbeddingConfigMetadata(
                model=str(meta["embedding_model"]),
                revision=str(meta.get("embedding_model_revision", "")),
                dimension=int(meta["embedding_dimension"]),
                normalize=bool(meta.get("embedding_normalize", True)),
            )
        return None

    def _ensure_compatible_config(
        self,
        snapshot_id: str,
        embedding_config: EmbeddingConfigMetadata,
    ) -> None:
        if self._index_config is None:
            self._index_config = embedding_config
            # Persist config into collection metadata if supported by Chroma client.
            modify = getattr(self._collection, "modify", None)
            if callable(modify):
                modify(
                    metadata={
                        "embedding_model": embedding_config.model,
                        "embedding_model_revision": embedding_config.revision,
                        "embedding_dimension": embedding_config.dimension,
                        "embedding_normalize": embedding_config.normalize,
                    }
                )
        elif self._index_config != embedding_config:
            raise InvalidInputError(
                "Incompatible embedding configuration for vector index; reindexing is required.",
                details={
                    "expected": self._index_config.model_dump(),
                    "received": embedding_config.model_dump(),
                },
            )

        existing_snap_cfg = self._snapshot_configs.get(snapshot_id)
        if existing_snap_cfg is not None and existing_snap_cfg != embedding_config:
            raise InvalidInputError(
                "Snapshot embedding configuration mismatch; full snapshot reindex required.",
                details={"snapshot_id": snapshot_id},
            )
        self._snapshot_configs[snapshot_id] = embedding_config

    def upsert(
        self,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        embedding_config: EmbeddingConfigMetadata,
    ) -> None:
        """Store chunk embeddings with strict snapshot_id metadata and dimension checks."""
        if len(chunks) != len(vectors):
            raise InvalidInputError(
                "Chunk count must match vector count during upsert.",
                details={"chunks": len(chunks), "vectors": len(vectors)},
            )
        if not chunks:
            return

        snapshot_ids = {chunk.snapshot_id for chunk in chunks}
        if len(snapshot_ids) != 1:
            raise InvalidInputError("All chunks in a single upsert batch must share snapshot_id.")
        snapshot_id = next(iter(snapshot_ids))
        self._ensure_compatible_config(snapshot_id, embedding_config)

        ids: list[str] = []
        embeddings: list[list[float]] = []
        documents: list[str] = []
        metadatas: list[dict[str, str | int]] = []

        for chunk, vec in zip(chunks, vectors, strict=True):
            if len(vec) != embedding_config.dimension:
                raise InvalidInputError(
                    "Vector dimension does not match embedding_config.dimension.",
                    details={"expected": embedding_config.dimension, "actual": len(vec)},
                )
            ids.append(chunk.id)
            embeddings.append([float(x) for x in vec])
            documents.append(chunk.text)
            metadatas.append(
                {
                    "snapshot_id": chunk.snapshot_id,
                    "file_id": chunk.file_id,
                    "path": chunk.path,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "symbol_id": chunk.symbol_id or "",
                    "content_hash": chunk.content_hash,
                    "embedding_model": embedding_config.model,
                    "embedding_dimension": embedding_config.dimension,
                }
            )

        self._collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def search(
        self, snapshot_id: EntityId, vector: Sequence[float], limit: int
    ) -> list[SearchHit]:
        """Search vector neighbors strictly scoped to a single snapshot_id."""
        if limit < 1:
            raise InvalidInputError("Search limit must be >= 1.")
        if not vector:
            raise InvalidInputError("Query vector must be non-empty.")

        if self._index_config is not None and len(vector) != self._index_config.dimension:
            raise InvalidInputError(
                "Query vector dimension does not match vector index dimension.",
                details={
                    "expected": self._index_config.dimension,
                    "actual": len(vector),
                },
            )

        total_count = int(self._collection.count())
        if total_count == 0:
            return []

        snapshot_docs = self._collection.get(where={"snapshot_id": snapshot_id}, include=[])
        matching_count = len(snapshot_docs.get("ids") or [])
        if matching_count == 0:
            return []

        result = self._collection.query(
            query_embeddings=[[float(x) for x in vector]],
            n_results=min(limit, matching_count),
            where={"snapshot_id": snapshot_id},
            include=["documents", "metadatas", "distances"],
        )

        ids_batch = (result.get("ids") or [[]])[0]
        docs_batch = (result.get("documents") or [[]])[0]
        metas_batch = (result.get("metadatas") or [[]])[0]
        dists_batch = (result.get("distances") or [[]])[0]

        hits: list[SearchHit] = []
        for chunk_id, text, meta, dist in zip(
            ids_batch, docs_batch, metas_batch, dists_batch, strict=True
        ):
            raw_symbol = str(meta.get("symbol_id", ""))
            chunk = Chunk(
                id=str(chunk_id),
                snapshot_id=str(meta["snapshot_id"]),
                file_id=str(meta["file_id"]),
                path=str(meta["path"]),
                start_line=int(meta["start_line"]),
                end_line=int(meta["end_line"]),
                text=str(text),
                symbol_id=raw_symbol if raw_symbol else None,
                content_hash=str(meta["content_hash"]),
            )
            score = 1.0 - float(dist)
            hits.append(
                SearchHit(
                    chunk=chunk,
                    score=score,
                    retrieval_method=RetrievalMethod.VECTOR,
                )
            )

        hits.sort(
            key=lambda h: (-h.score, h.chunk.path, h.chunk.start_line, h.chunk.id),
        )
        return hits

    def delete_snapshot(self, snapshot_id: EntityId) -> None:
        """Delete all vector entries belonging to snapshot_id."""
        self._snapshot_configs.pop(snapshot_id, None)
        if int(self._collection.count()) == 0:
            return
        self._collection.delete(where={"snapshot_id": snapshot_id})
