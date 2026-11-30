"""Phase 01 vertical-slice composition wiring ingestion, chunking, Chroma, and RAG."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from app.contracts.models import (
    Answer,
    Chunk,
    EmbeddingConfigMetadata,
    EntityId,
    RepoInput,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    new_entity_id,
)
from app.contracts.protocols import Chunker, Embedder, LLMProvider, RepositoryReader, VectorIndex
from app.intelligence.baseline_rag import BaselineRAGOrchestrator
from app.storage.memory import InMemoryStorageBundle

PARSER_VERSION_BASELINE = "phase01-line-v1"


class VerticalSliceService:
    """Composes the Phase 01 local ingestion-to-RAG pipeline over temporary memory stores."""

    def __init__(
        self,
        *,
        reader: RepositoryReader,
        chunker: Chunker,
        embedder: Embedder,
        vector_index: VectorIndex,
        llm_provider: LLMProvider,
        storage: InMemoryStorageBundle | None = None,
        top_k: int = 8,
    ) -> None:
        self._reader = reader
        self._chunker = chunker
        self._embedder = embedder
        self._vector_index = vector_index
        self._storage = storage or InMemoryStorageBundle()
        self._orchestrator = BaselineRAGOrchestrator(
            repositories=self._storage.repositories,
            snapshots=self._storage.snapshots,
            embedder=embedder,
            vector_index=vector_index,
            llm_provider=llm_provider,
            top_k=top_k,
        )

    @property
    def storage(self) -> InMemoryStorageBundle:
        return self._storage

    def ingest_local(
        self,
        location: str,
        *,
        name: str | None = None,
        allow_external_llm: bool = False,
    ) -> tuple[Repository, Snapshot]:
        """Ingest, chunk, embed, and index a local repository into a READY snapshot."""
        source = RepoInput(kind=RepoSourceKind.LOCAL, location=location)
        now = datetime.now(UTC)
        repo_id = new_entity_id()
        snapshot_id = new_entity_id()
        repo_name = name or Path(location.rstrip("/\\")).name or "local-repo"

        repo = self._storage.repositories.create(
            Repository(
                id=repo_id,
                name=repo_name,
                source_kind=RepoSourceKind.LOCAL,
                source_location=location,
                allow_external_llm=allow_external_llm,
                active_snapshot_id=None,
                created_at=now,
            )
        )

        embedding_meta = EmbeddingConfigMetadata(
            model=self._embedder.model_name,
            revision=self._embedder.model_revision,
            dimension=self._embedder.dimension,
            normalize=getattr(self._embedder, "normalize", True),
        )

        candidates = list(self._reader.read(source))
        revision_digest = hashlib.sha256(
            "|".join(f"{c.path}:{c.content_hash}" for c in candidates).encode("utf-8")
        ).hexdigest()[:16]

        snapshot = self._storage.snapshots.create(
            Snapshot(
                id=snapshot_id,
                repo_id=repo.id,
                revision=f"local-{revision_digest}",
                status=SnapshotStatus.STAGING,
                parser_version=PARSER_VERSION_BASELINE,
                embedding_model=embedding_meta.model,
                embedding_model_revision=embedding_meta.revision,
                embedding_dimension=embedding_meta.dimension,
                embedding_normalize=embedding_meta.normalize,
                created_at=now,
            )
        )

        source_files: list[SourceFile] = []
        all_chunks: list[Chunk] = []

        for cand in candidates:
            sf = SourceFile(
                id=new_entity_id(),
                snapshot_id=snapshot.id,
                path=cand.path,
                content=cand.content,
                content_hash=cand.content_hash,
                language=cand.language,
                line_count=cand.line_count,
            )
            source_files.append(sf)
            all_chunks.extend(self._chunker.chunk(sf))

        self._storage.files.save_many(source_files)
        self._storage.chunks.save_many(all_chunks)

        if all_chunks:
            vectors = self._embedder.embed([chunk.text for chunk in all_chunks])
            self._vector_index.upsert(all_chunks, vectors, embedding_meta)

        ready_snapshot = self._storage.snapshots.update_status(snapshot.id, SnapshotStatus.READY)
        updated_repo = self._storage.repositories.set_active_snapshot(repo.id, ready_snapshot.id)
        return updated_repo, ready_snapshot

    def ask(self, snapshot_id: EntityId, question: str) -> Answer:
        """Ask a grounded question against a READY snapshot."""
        return self._orchestrator.answer(snapshot_id, question)
