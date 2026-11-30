"""Temporary in-memory metadata store for Phase 01 (replaced by PostgreSQL in Phase 05)."""

from __future__ import annotations

from collections.abc import Sequence

from app.contracts.models import (
    Chunk,
    EntityId,
    Repository,
    Snapshot,
    SnapshotStatus,
    SourceFile,
)
from app.core.errors import NotFoundError


class InMemoryRepositoryStore:
    """In-memory RepositoryStore adapter (temporary for Phase 01)."""

    def __init__(self) -> None:
        self._items: dict[EntityId, Repository] = {}

    def create(self, repo: Repository) -> Repository:
        self._items[repo.id] = repo
        return repo

    def get(self, repo_id: EntityId) -> Repository | None:
        return self._items.get(repo_id)

    def list_paginated(self, limit: int, offset: int) -> tuple[list[Repository], int]:
        ordered = sorted(self._items.values(), key=lambda r: (r.created_at, r.id))
        return ordered[offset : offset + limit], len(ordered)

    def set_active_snapshot(
        self, repo_id: EntityId, snapshot_id: EntityId | None
    ) -> Repository:
        existing = self._items.get(repo_id)
        if existing is None:
            raise NotFoundError("Repository not found.", details={"repo_id": repo_id})
        updated = existing.model_copy(update={"active_snapshot_id": snapshot_id})
        self._items[repo_id] = updated
        return updated

    def delete(self, repo_id: EntityId) -> None:
        self._items.pop(repo_id, None)


class InMemorySnapshotStore:
    """In-memory SnapshotStore adapter (temporary for Phase 01)."""

    def __init__(self) -> None:
        self._items: dict[EntityId, Snapshot] = {}

    def create(self, snapshot: Snapshot) -> Snapshot:
        self._items[snapshot.id] = snapshot
        return snapshot

    def get(self, snapshot_id: EntityId) -> Snapshot | None:
        return self._items.get(snapshot_id)

    def list_by_repo(self, repo_id: EntityId) -> list[Snapshot]:
        return sorted(
            [s for s in self._items.values() if s.repo_id == repo_id],
            key=lambda s: (s.created_at, s.id),
        )

    def update_status(self, snapshot_id: EntityId, status: SnapshotStatus) -> Snapshot:
        existing = self._items.get(snapshot_id)
        if existing is None:
            raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
        updated = existing.model_copy(update={"status": status})
        self._items[snapshot_id] = updated
        return updated

    def delete(self, snapshot_id: EntityId) -> None:
        self._items.pop(snapshot_id, None)


class InMemoryFileStore:
    """In-memory FileStore adapter (temporary for Phase 01)."""

    def __init__(self) -> None:
        self._items: dict[tuple[EntityId, EntityId], SourceFile] = {}

    def save_many(self, files: Sequence[SourceFile]) -> None:
        for f in files:
            self._items[(f.snapshot_id, f.id)] = f

    def get(self, snapshot_id: EntityId, file_id: EntityId) -> SourceFile | None:
        return self._items.get((snapshot_id, file_id))

    def get_by_path(self, snapshot_id: EntityId, path: str) -> SourceFile | None:
        for (sid, _fid), f in self._items.items():
            if sid == snapshot_id and f.path == path:
                return f
        return None

    def list_by_snapshot(
        self, snapshot_id: EntityId, limit: int, offset: int
    ) -> tuple[list[SourceFile], int]:
        matching = sorted(
            [f for (sid, _), f in self._items.items() if sid == snapshot_id],
            key=lambda f: f.path,
        )
        return matching[offset : offset + limit], len(matching)


class InMemoryChunkStore:
    """In-memory ChunkStore adapter (temporary for Phase 01)."""

    def __init__(self) -> None:
        self._items: dict[tuple[EntityId, EntityId], Chunk] = {}

    def save_many(self, chunks: Sequence[Chunk]) -> None:
        for chunk in chunks:
            self._items[(chunk.snapshot_id, chunk.id)] = chunk

    def get_many(self, snapshot_id: EntityId, chunk_ids: Sequence[EntityId]) -> list[Chunk]:
        results: list[Chunk] = []
        for cid in chunk_ids:
            found = self._items.get((snapshot_id, cid))
            if found is not None:
                results.append(found)
        return results

    def list_by_snapshot(
        self, snapshot_id: EntityId, file_id: EntityId | None = None
    ) -> list[Chunk]:
        matching = [
            chunk
            for (sid, _), chunk in self._items.items()
            if sid == snapshot_id and (file_id is None or chunk.file_id == file_id)
        ]
        return sorted(matching, key=lambda c: (c.path, c.start_line, c.end_line, c.id))


class InMemoryStorageBundle:
    """Convenience container grouping temporary Phase 01 in-memory stores."""

    def __init__(self) -> None:
        self.repositories = InMemoryRepositoryStore()
        self.snapshots = InMemorySnapshotStore()
        self.files = InMemoryFileStore()
        self.chunks = InMemoryChunkStore()
