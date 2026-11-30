# `backend/app/storage/memory.py`

## Purpose
Temporary Phase 01 in-memory adapters (`InMemoryRepositoryStore`, `InMemorySnapshotStore`, `InMemoryFileStore`, `InMemoryChunkStore`, `InMemoryStorageBundle`) implementing frozen Phase 00 storage protocols until Phase 05 introduces PostgreSQL persistence.

## Limitations & Phase 05 Replacement
- State is non-persistent across process restarts.
- Replaced cleanly in Phase 05 without changing service contracts because all methods match `app.contracts.protocols`.
