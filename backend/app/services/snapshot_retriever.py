"""Service-layer Retriever wrapper providing snapshot eligibility checks and lazy BM25 rebuild."""

from __future__ import annotations

import threading
from typing import Any

from app.contracts.models import EntityId, SearchFilters, SearchHit, SnapshotStatus
from app.contracts.protocols import ChunkStore, KeywordIndex, Retriever, SnapshotStore
from app.core.errors import NotFoundError, SnapshotNotReadyError


class SnapshotAwareRetriever:
    """Wraps a Retriever to enforce READY snapshot status and deterministic BM25 reconstruction."""

    def __init__(
        self,
        *,
        retriever: Retriever,
        keyword_index: KeywordIndex,
        snapshots: SnapshotStore,
        chunks: ChunkStore,
    ) -> None:
        self._retriever = retriever
        self._keyword_index = keyword_index
        self._snapshots = snapshots
        self._chunks = chunks
        self._state_lock = threading.Lock()
        self._hydrated_snapshots: set[EntityId] = set()
        self._snapshot_locks: dict[EntityId, threading.Lock] = {}

    def _lock_for_snapshot(self, snapshot_id: EntityId) -> threading.Lock:
        with self._state_lock:
            lock = self._snapshot_locks.get(snapshot_id)
            if lock is None:
                lock = threading.Lock()
                self._snapshot_locks[snapshot_id] = lock
            return lock

    def _is_bm25_populated(self, snapshot_id: EntityId) -> bool:
        with self._state_lock:
            tracked = snapshot_id in self._hydrated_snapshots
        if not tracked:
            return False

        # Detect external direct eviction or fresh KeywordIndex instance cleanly.
        internal_map: Any = getattr(self._keyword_index, "_snapshots", None)
        if isinstance(internal_map, dict):
            return snapshot_id in internal_map
        return True

    def mark_hydrated(self, snapshot_id: EntityId) -> None:
        """Record that keyword_index already contains current BM25 state for snapshot_id."""
        with self._state_lock:
            self._hydrated_snapshots.add(snapshot_id)

    def evict(self, snapshot_id: EntityId) -> None:
        """Evict non-active in-memory BM25 state without deleting PostgreSQL or Chroma data."""
        snap_lock = self._lock_for_snapshot(snapshot_id)
        with snap_lock:
            self._keyword_index.delete_snapshot(snapshot_id)
            with self._state_lock:
                self._hydrated_snapshots.discard(snapshot_id)

    def ensure_bm25_ready(self, snapshot_id: EntityId) -> bool:
        """Verify READY status and rebuild BM25 from PostgreSQL chunks if evicted or missing.

        Returns True when reconstruction ran from authoritative ChunkStore, False on cache hit.
        """
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
        if snapshot.status != SnapshotStatus.READY:
            raise SnapshotNotReadyError(
                "Snapshot is not ready for retrieval.",
                details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
            )

        if self._is_bm25_populated(snapshot_id):
            return False

        snap_lock = self._lock_for_snapshot(snapshot_id)
        with snap_lock:
            # Re-check snapshot eligibility and hydration inside per-snapshot lock.
            rechecked = self._snapshots.get(snapshot_id)
            if rechecked is None:
                raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
            if rechecked.status != SnapshotStatus.READY:
                raise SnapshotNotReadyError(
                    "Snapshot is not ready for retrieval.",
                    details={"snapshot_id": snapshot_id, "status": rechecked.status.value},
                )
            if self._is_bm25_populated(snapshot_id):
                return False

            authoritative_chunks = self._chunks.list_by_snapshot(snapshot_id)
            self._keyword_index.index_chunks(snapshot_id, authoritative_chunks)
            with self._state_lock:
                self._hydrated_snapshots.add(snapshot_id)
            return True

    def search(
        self,
        snapshot_id: EntityId,
        query: str,
        limit: int,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        """Search a READY snapshot with guaranteed BM25 + vector hybrid availability."""
        self.ensure_bm25_ready(snapshot_id)
        return self._retriever.search(snapshot_id, query, limit, filters=filters)
