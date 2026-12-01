"""Temporary in-memory metadata stores for Phases 01-04 (PostgreSQL in Phase 05)."""

from __future__ import annotations

from collections.abc import Sequence

from app.contracts.models import (
    Chunk,
    EdgeKind,
    EntityId,
    GraphResult,
    ImportRef,
    Report,
    Repository,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    SummaryRecord,
    SummaryScopeKind,
    Symbol,
)
from app.contracts.protocols import FileStore
from app.core.errors import InvalidInputError, NotFoundError
from app.graph.query import NetworkXGraphQuery


class InMemoryRepositoryStore:
    """In-memory RepositoryStore adapter (temporary for Phases 01-04)."""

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
    """In-memory SnapshotStore adapter (temporary for Phases 01-04)."""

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
    """In-memory FileStore adapter (temporary for Phases 01-04)."""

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


class InMemorySymbolStore:
    """In-memory SymbolStore adapter enforcing snapshot isolation via FileStore."""

    def __init__(self, file_store: FileStore | None = None) -> None:
        self._file_store = file_store
        self._symbols: dict[EntityId, Symbol] = {}
        self._imports_by_file: dict[EntityId, list[ImportRef]] = {}

    def save_many(self, symbols: Sequence[Symbol], imports: Sequence[ImportRef]) -> None:
        for sym in symbols:
            self._symbols[sym.id] = sym
        for imp in imports:
            bucket = self._imports_by_file.setdefault(imp.file_id, [])
            if imp not in bucket:
                bucket.append(imp)
                bucket.sort(key=lambda item: (item.line, item.module, item.imported_name or ""))

    def get(self, snapshot_id: EntityId, symbol_id: EntityId) -> Symbol | None:
        sym = self._symbols.get(symbol_id)
        if sym is None:
            return None
        if self._file_store is not None and self._file_store.get(snapshot_id, sym.file_id) is None:
            return None
        return sym

    def list_by_snapshot(
        self,
        snapshot_id: EntityId,
        file_id: EntityId | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Symbol], int]:
        if file_id is not None and self._file_store is not None:
            if self._file_store.get(snapshot_id, file_id) is None:
                return [], 0

        matching: list[Symbol] = []
        for sym in self._symbols.values():
            if file_id is not None and sym.file_id != file_id:
                continue
            if (
                self._file_store is not None
                and self._file_store.get(snapshot_id, sym.file_id) is None
            ):
                continue
            matching.append(sym)

        matching.sort(
            key=lambda s: (s.file_id, s.start_line, s.end_line, s.qualified_name, s.id)
        )
        return matching[offset : offset + limit], len(matching)

    def list_imports_by_file(self, file_id: EntityId) -> list[ImportRef]:
        return list(self._imports_by_file.get(file_id, []))


class InMemoryGraphStore:
    """In-memory GraphStore + GraphQuery adapter backed by NetworkXGraphQuery."""

    def __init__(self) -> None:
        self._graphs: dict[EntityId, GraphResult] = {}
        self._query = NetworkXGraphQuery()

    def save_graph(self, snapshot_id: EntityId, graph: GraphResult) -> None:
        for node in graph.nodes:
            if node.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "GraphNode snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": node.snapshot_id},
                )
        for edge in graph.edges:
            if edge.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "Edge snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": edge.snapshot_id},
                )
        for ref in graph.unresolved:
            if ref.snapshot_id != snapshot_id:
                raise InvalidInputError(
                    "UnresolvedReference snapshot_id does not match target snapshot_id.",
                    details={"expected": snapshot_id, "actual": ref.snapshot_id},
                )

        # Store defensive copy using frozen contract models.
        snapshot_copy = GraphResult(
            nodes=list(graph.nodes),
            edges=list(graph.edges),
            unresolved=list(graph.unresolved),
        )
        self._graphs[snapshot_id] = snapshot_copy
        self._query.register_graph(snapshot_id, snapshot_copy)

    def load_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        return self._query.get_graph(
            snapshot_id,
            node_id=node_id,
            depth=depth,
            kind=kind,
            limit=limit,
        )

    def get_graph(
        self,
        snapshot_id: EntityId,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        return self._query.get_graph(
            snapshot_id,
            node_id=node_id,
            depth=depth,
            kind=kind,
            limit=limit,
        )

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        return self._query.get_neighbors(
            snapshot_id,
            node_id,
            depth=depth,
            kind=kind,
            limit=limit,
        )


class InMemoryChunkStore:
    """In-memory ChunkStore adapter (temporary for Phases 01-04)."""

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


class InMemorySummaryStore:
    """In-memory SummaryStore adapter matching PostgreSQL snapshot-scoped upsert semantics."""

    def __init__(self) -> None:
        self._items: dict[tuple[EntityId, SummaryScopeKind, str], SummaryRecord] = {}

    def save(self, summary: SummaryRecord) -> SummaryRecord:
        stored = summary.model_copy(deep=True)
        self._items[(stored.snapshot_id, stored.scope_kind, stored.scope_id)] = stored
        return stored.model_copy(deep=True)

    def get(
        self,
        snapshot_id: EntityId,
        scope_kind: SummaryScopeKind,
        scope_id: str,
    ) -> SummaryRecord | None:
        found = self._items.get((snapshot_id, scope_kind, scope_id))
        return found.model_copy(deep=True) if found is not None else None

    def list_by_snapshot(self, snapshot_id: EntityId) -> list[SummaryRecord]:
        matching = [
            record.model_copy(deep=True)
            for (sid, _kind, _scope), record in self._items.items()
            if sid == snapshot_id
        ]
        return sorted(matching, key=lambda item: (item.scope_kind.value, item.scope_id))


class InMemoryReportStore:
    """In-memory ReportStore adapter matching PostgreSQL latest-report ordering."""

    def __init__(self) -> None:
        self._items: dict[EntityId, Report] = {}

    def save(self, report: Report) -> Report:
        stored = report.model_copy(deep=True)
        self._items[stored.id] = stored
        return stored.model_copy(deep=True)

    def get_latest(self, snapshot_id: EntityId) -> Report | None:
        matching = [
            report for report in self._items.values() if report.snapshot_id == snapshot_id
        ]
        if not matching:
            return None
        latest = max(matching, key=lambda item: (item.created_at, item.id))
        return latest.model_copy(deep=True)


class InMemoryStorageBundle:
    """Convenience container grouping temporary in-memory stores."""

    def __init__(self) -> None:
        self.repositories = InMemoryRepositoryStore()
        self.snapshots = InMemorySnapshotStore()
        self.files = InMemoryFileStore()
        self.symbols = InMemorySymbolStore(self.files)
        self.graphs = InMemoryGraphStore()
        self.chunks = InMemoryChunkStore()
        self.summaries = InMemorySummaryStore()
        self.reports = InMemoryReportStore()
