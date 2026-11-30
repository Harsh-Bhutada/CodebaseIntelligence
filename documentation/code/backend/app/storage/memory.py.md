# `backend/app/storage/memory.py`

## Purpose
Temporary in-memory metadata stores implementing frozen Phase 00 storage protocols (`RepositoryStore`, `SnapshotStore`, `FileStore`, `SymbolStore`, `GraphStore`, `ChunkStore`) for Phases 01–04 until PostgreSQL persistence is added in Phase 05.

## Classes Added/Updated in Phase 04
- `InMemorySymbolStore(file_store=None)`: Implements `SymbolStore` (`save_many`, `get`, `list_by_snapshot`, `list_imports_by_file`), verifying `file_store.get(snapshot_id, symbol.file_id)` so symbols never leak across snapshots.
- `InMemoryGraphStore`: Implements both `GraphStore` (`save_graph`, `load_graph`) and `GraphQuery` (`get_graph`, `get_neighbors`) backed by `NetworkXGraphQuery`; validates `snapshot_id` ownership on all nodes/edges/unresolved entries and stores defensive copies.
- `InMemoryStorageBundle`: Extended with `self.symbols = InMemorySymbolStore(self.files)` and `self.graphs = InMemoryGraphStore()`.

## Retention & Limitations
- Non-persistent across process restarts; retained historical snapshots remain in RAM until process exit.
- Tested in `backend/tests/unit/test_memory_stores_and_rag_paths.py`.
