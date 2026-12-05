"""Integrated repository analysis engine composing Phases 01-03 via frozen protocols."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.contracts.models import (
    Answer,
    Chunk,
    EdgeKind,
    EmbeddingConfigMetadata,
    EntityId,
    FileCandidate,
    GraphResult,
    ImportRef,
    LLMMessage,
    ParseDiagnostic,
    ParseResult,
    RepoInput,
    Repository,
    RepoSourceKind,
    SearchFilters,
    SearchHit,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    Symbol,
    new_entity_id,
)
from app.contracts.protocols import (
    Chunker,
    ChunkStore,
    Embedder,
    FileStore,
    GraphBuilder,
    GraphQuery,
    GraphStore,
    KeywordIndex,
    LLMProvider,
    Orchestrator,
    Parser,
    RepositoryReader,
    RepositoryStore,
    Retriever,
    SnapshotStore,
    SymbolStore,
    VectorIndex,
)
from app.core.errors import NotFoundError, SnapshotNotReadyError, redact_secrets
from app.graph.builder import StaticGraphBuilder
from app.intelligence.baseline_rag import BaselineRAGOrchestrator
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.reranker import Reranker
from app.storage.memory import InMemoryStorageBundle

PARSER_VERSION_INTEGRATED = "phase04-ast-graph-v1"
_TOKEN_SPLIT_CHUNK_NAMESPACE = uuid.UUID("b9d8c112-4091-4f5a-8e33-2c138e047099")


def _split_chunk_id(chunk: Chunk, start_line: int, end_line: int, part_index: int) -> str:
    seed = (
        f"{chunk.snapshot_id}:{chunk.file_id}:{chunk.id}:{start_line}:"
        f"{end_line}:{chunk.symbol_id or ''}:{part_index}"
    )
    return str(uuid.uuid5(_TOKEN_SPLIT_CHUNK_NAMESPACE, seed))


def _fit_token_line_slice(
    line: str,
    start_char: int,
    *,
    count_tokens: Callable[[str], int | None],
    max_tokens: int,
) -> int:
    """Binary-search longest non-empty prefix of `line[start_char:]` fitting within `max_tokens`."""
    lo = start_char + 1
    hi = len(line)
    best = lo
    while lo <= hi:
        mid = (lo + hi) // 2
        count = count_tokens(line[start_char:mid])
        if count is None or count <= max_tokens:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _split_oversized_token_chunks(
    chunks: Sequence[Chunk],
    *,
    count_tokens: Callable[[str], int | None],
    max_tokens: int,
) -> list[Chunk]:
    """Ensure every persisted chunk fits within the active embedder's token ceiling."""
    if max_tokens < 1:
        return list(chunks)

    fitted: list[Chunk] = []
    for chunk in chunks:
        tok_count = count_tokens(chunk.text)
        if tok_count is None or tok_count <= max_tokens:
            fitted.append(chunk)
            continue

        lines = chunk.text.splitlines()
        part_idx = 0
        idx = 0
        total_lines = len(lines)
        while idx < total_lines:
            end_idx = idx
            while end_idx < total_lines:
                candidate = "\n".join(lines[idx : end_idx + 1])
                cand_tokens = count_tokens(candidate)
                if cand_tokens is not None and cand_tokens > max_tokens:
                    break
                end_idx += 1

            if end_idx == idx:
                line_num = chunk.start_line + idx
                long_line = lines[idx]
                if long_line.strip():
                    pos = 0
                    while pos < len(long_line):
                        next_pos = _fit_token_line_slice(
                            long_line, pos, count_tokens=count_tokens, max_tokens=max_tokens
                        )
                        seg = long_line[pos:next_pos]
                        if seg.strip():
                            fitted.append(
                                Chunk(
                                    id=_split_chunk_id(chunk, line_num, line_num, part_idx),
                                    snapshot_id=chunk.snapshot_id,
                                    file_id=chunk.file_id,
                                    path=chunk.path,
                                    start_line=line_num,
                                    end_line=line_num,
                                    text=seg,
                                    symbol_id=chunk.symbol_id,
                                    content_hash=(
                                        f"sha256:{hashlib.sha256(seg.encode('utf-8')).hexdigest()}"
                                    ),
                                )
                            )
                            part_idx += 1
                        pos = next_pos
                idx += 1
                continue

            sub_text = "\n".join(lines[idx:end_idx])
            if sub_text.strip():
                s_line = chunk.start_line + idx
                e_line = chunk.start_line + end_idx - 1
                fitted.append(
                    Chunk(
                        id=_split_chunk_id(chunk, s_line, e_line, part_idx),
                        snapshot_id=chunk.snapshot_id,
                        file_id=chunk.file_id,
                        path=chunk.path,
                        start_line=s_line,
                        end_line=e_line,
                        text=sub_text,
                        symbol_id=chunk.symbol_id,
                        content_hash=(
                            f"sha256:{hashlib.sha256(sub_text.encode('utf-8')).hexdigest()}"
                        ),
                    )
                )
                part_idx += 1
            idx = end_idx

    return fitted


@dataclass(frozen=True)
class AnalysisResult:
    """Structured output produced by a completed integrated snapshot analysis."""

    repository: Repository
    snapshot: Snapshot
    files: tuple[SourceFile, ...]
    symbols: tuple[Symbol, ...]
    imports: tuple[ImportRef, ...]
    chunks: tuple[Chunk, ...]
    graph: GraphResult
    diagnostics: tuple[ParseDiagnostic, ...]


@dataclass(frozen=True)
class AnalysisFailureRecord:
    """Authoritative failure and compensating-cleanup record for a FAILED snapshot."""

    snapshot_id: EntityId
    repo_id: EntityId
    stage: str
    error_type: str
    error_message: str
    cleanup_attempted: bool
    cleanup_succeeded: bool
    cleanup_errors: tuple[str, ...]


class IntegratedAnalysisEngine:
    """Protocol-driven modular monolith composing AST, graph, hybrid retrieval, and RAG."""

    def __init__(
        self,
        *,
        reader: RepositoryReader,
        parser: Parser,
        chunker: Chunker,
        graph_builder: GraphBuilder,
        graph_query: GraphQuery,
        embedder: Embedder,
        vector_index: VectorIndex,
        keyword_index: KeywordIndex,
        llm_provider: LLMProvider,
        repositories: RepositoryStore,
        snapshots: SnapshotStore,
        files: FileStore,
        symbols: SymbolStore,
        graphs: GraphStore,
        chunks: ChunkStore,
        retriever: Retriever | None = None,
        orchestrator: Orchestrator | None = None,
        reranker: Reranker | None = None,
        top_k: int = 8,
    ) -> None:
        self._reader = reader
        self._parser = parser
        self._chunker = chunker
        self._graph_builder = graph_builder
        self._graph_query = graph_query
        self._embedder = embedder
        self._vector_index = vector_index
        self._keyword_index = keyword_index
        self._repositories = repositories
        self._snapshots = snapshots
        self._files = files
        self._symbols = symbols
        self._graphs = graphs
        self._chunks = chunks
        self._failures: dict[EntityId, AnalysisFailureRecord] = {}

        if retriever is not None:
            self._retriever: Retriever = retriever
        else:
            expander = GraphContextExpander(
                graph_query=graph_query,
                chunk_store=chunks,
            )
            self._retriever = HybridRetriever(
                embedder=embedder,
                vector_index=vector_index,
                keyword_index=keyword_index,
                reranker=reranker,
                graph_expander=expander,
                file_store=files,
                symbol_store=symbols,
            )

        self._orchestrator: Orchestrator = orchestrator or BaselineRAGOrchestrator(
            repositories=repositories,
            snapshots=snapshots,
            retriever=self._retriever,
            llm_provider=llm_provider,
            top_k=top_k,
        )

    @classmethod
    def create_in_memory(
        cls,
        *,
        reader: RepositoryReader,
        embedder: Embedder,
        vector_index: VectorIndex,
        llm_provider: LLMProvider,
        parser: Parser | None = None,
        chunker: Chunker | None = None,
        graph_builder: GraphBuilder | None = None,
        keyword_index: KeywordIndex | None = None,
        reranker: Reranker | None = None,
        storage: InMemoryStorageBundle | None = None,
        top_k: int = 8,
    ) -> IntegratedAnalysisEngine:
        """Assemble an IntegratedAnalysisEngine backed by temporary in-memory stores."""
        bundle = storage or InMemoryStorageBundle()
        return cls(
            reader=reader,
            parser=parser or PythonASTParser(),
            chunker=chunker or SymbolAwareChunker(),
            graph_builder=graph_builder or StaticGraphBuilder(),
            graph_query=bundle.graphs,
            embedder=embedder,
            vector_index=vector_index,
            keyword_index=keyword_index or InMemoryBM25KeywordIndex(),
            llm_provider=llm_provider,
            repositories=bundle.repositories,
            snapshots=bundle.snapshots,
            files=bundle.files,
            symbols=bundle.symbols,
            graphs=bundle.graphs,
            chunks=bundle.chunks,
            reranker=reranker,
            top_k=top_k,
        )

    def ingest_local(
        self,
        location: str,
        *,
        name: str | None = None,
        allow_external_llm: bool = False,
    ) -> AnalysisResult:
        """Create a repository and run a full staged snapshot analysis pipeline."""
        source = RepoInput(kind=RepoSourceKind.LOCAL, location=location)
        candidates = list(self._reader.read(source))

        now = datetime.now(UTC)
        repo = self._repositories.create(
            Repository(
                id=new_entity_id(),
                name=name or Path(location.rstrip("/\\")).name or "local-repo",
                source_kind=RepoSourceKind.LOCAL,
                source_location=location,
                allow_external_llm=allow_external_llm,
                active_snapshot_id=None,
                created_at=now,
            )
        )
        snapshot = self._create_staging_snapshot(repo.id, candidates, now)
        return self._run_snapshot_pipeline(repo, snapshot, candidates)

    def reindex(self, repo_id: EntityId) -> AnalysisResult:
        """Analyze a fresh snapshot without mutating or mixing prior READY snapshots."""
        repo = self._repositories.get(repo_id)
        if repo is None:
            raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

        source = RepoInput(kind=repo.source_kind, location=repo.source_location)
        candidates = list(self._reader.read(source))
        snapshot = self._create_staging_snapshot(repo.id, candidates, datetime.now(UTC))
        return self._run_snapshot_pipeline(repo, snapshot, candidates)

    def _create_staging_snapshot(
        self,
        repo_id: EntityId,
        candidates: Sequence[FileCandidate],
        created_at: datetime,
        *,
        revision: str | None = None,
    ) -> Snapshot:
        if revision is None:
            revision_digest = hashlib.sha256(
                "|".join(f"{c.path}:{c.content_hash}" for c in candidates).encode("utf-8")
            ).hexdigest()[:16]
            resolved_revision = f"local-{revision_digest}"
        else:
            resolved_revision = revision
        normalize = bool(getattr(self._embedder, "normalize", True))
        return self._snapshots.create(
            Snapshot(
                id=new_entity_id(),
                repo_id=repo_id,
                revision=resolved_revision,
                status=SnapshotStatus.STAGING,
                parser_version=PARSER_VERSION_INTEGRATED,
                embedding_model=self._embedder.model_name,
                embedding_model_revision=self._embedder.model_revision,
                embedding_dimension=self._embedder.dimension,
                embedding_normalize=normalize,
                created_at=created_at,
            )
        )

    def analyze_candidates_for_snapshot(
        self,
        repo: Repository,
        snapshot: Snapshot,
        candidates: Sequence[FileCandidate],
        *,
        on_stage: Callable[[str, float], None] | None = None,
    ) -> AnalysisResult:
        """Run AST, chunking, graph, persistence, indexing, and activation on a STAGING snapshot."""
        return self._run_snapshot_pipeline(repo, snapshot, candidates, on_stage=on_stage)

    def _run_snapshot_pipeline(
        self,
        repo: Repository,
        snapshot: Snapshot,
        candidates: Sequence[FileCandidate],
        *,
        on_stage: Callable[[str, float], None] | None = None,
    ) -> AnalysisResult:
        def _notify(stage_name: str, progress: float) -> None:
            if on_stage is not None:
                on_stage(stage_name, progress)

        stage = "parsing"
        _notify(stage, 0.30)
        embedding_meta = EmbeddingConfigMetadata(
            model=snapshot.embedding_model,
            revision=snapshot.embedding_model_revision,
            dimension=snapshot.embedding_dimension,
            normalize=snapshot.embedding_normalize,
        )

        try:
            source_files: list[SourceFile] = []
            parse_results: list[ParseResult] = []
            all_symbols: list[Symbol] = []
            all_imports: list[ImportRef] = []
            all_diagnostics: list[ParseDiagnostic] = []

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
                pr = self._parser.parse(sf)
                source_files.append(sf)
                parse_results.append(pr)
                all_symbols.extend(pr.symbols)
                all_imports.extend(pr.imports)
                all_diagnostics.extend(pr.diagnostics)

            stage = "chunking"
            _notify(stage, 0.45)
            all_chunks: list[Chunk] = []
            for sf, pr in zip(source_files, parse_results, strict=True):
                all_chunks.extend(self._chunker.chunk(sf, pr))

            token_counter = getattr(self._embedder, "count_tokens", None)
            max_tokens = getattr(self._embedder, "max_input_tokens", None)
            if callable(token_counter) and isinstance(max_tokens, int) and max_tokens > 0:
                all_chunks = _split_oversized_token_chunks(
                    all_chunks,
                    count_tokens=token_counter,
                    max_tokens=max_tokens,
                )

            seen_chunk_ids: set[str] = set()
            deduped_chunks: list[Chunk] = []
            for idx_chunk, ch in enumerate(all_chunks):
                if ch.id in seen_chunk_ids:
                    unique_id = str(
                        uuid.uuid5(_TOKEN_SPLIT_CHUNK_NAMESPACE, f"{ch.id}:dup:{idx_chunk}")
                    )
                    ch = ch.model_copy(update={"id": unique_id})
                seen_chunk_ids.add(ch.id)
                deduped_chunks.append(ch)
            all_chunks = deduped_chunks

            stage = "graphing"
            _notify(stage, 0.55)
            graph_result = self._graph_builder.build(snapshot.id, source_files, parse_results)

            stage = "persisting"
            _notify(stage, 0.65)
            self._files.save_many(source_files)
            self._symbols.save_many(all_symbols, all_imports)
            self._chunks.save_many(all_chunks)
            self._graphs.save_graph(snapshot.id, graph_result)
            register_fn: Any = getattr(self._graph_query, "register_graph", None)
            if id(self._graph_query) != id(self._graphs) and callable(register_fn):
                register_fn(snapshot.id, graph_result)

            stage = "keyword_indexing"
            _notify(stage, 0.72)
            if all_chunks:
                self._keyword_index.index_chunks(snapshot.id, all_chunks)

            stage = "embedding"
            _notify(stage, 0.80)
            vectors = self._embedder.embed([c.text for c in all_chunks]) if all_chunks else []

            stage = "vector_indexing"
            _notify(stage, 0.90)
            if all_chunks:
                self._vector_index.upsert(all_chunks, vectors, embedding_meta)

            stage = "finalizing"
            _notify(stage, 0.95)
            ready_snapshot = self._snapshots.update_status(snapshot.id, SnapshotStatus.READY)
            updated_repo = self._repositories.set_active_snapshot(repo.id, ready_snapshot.id)

            return AnalysisResult(
                repository=updated_repo,
                snapshot=ready_snapshot,
                files=tuple(source_files),
                symbols=tuple(all_symbols),
                imports=tuple(all_imports),
                chunks=tuple(all_chunks),
                graph=graph_result,
                diagnostics=tuple(all_diagnostics),
            )
        except Exception as exc:
            self._handle_pipeline_failure(repo.id, snapshot.id, stage, exc)
            raise

    def _handle_pipeline_failure(
        self,
        repo_id: EntityId,
        snapshot_id: EntityId,
        stage: str,
        exc: Exception,
    ) -> None:
        cleanup_errors: list[str] = []

        try:
            self._snapshots.update_status(snapshot_id, SnapshotStatus.FAILED)
        except Exception as status_exc:
            cleanup_errors.append(
                f"status_update: {type(status_exc).__name__}: {redact_secrets(str(status_exc))}"
            )

        for label, cleaner in (
            ("vector_index", self._vector_index.delete_snapshot),
            ("keyword_index", self._keyword_index.delete_snapshot),
        ):
            try:
                cleaner(snapshot_id)
            except Exception as clean_exc:
                cleanup_errors.append(
                    f"{label}: {type(clean_exc).__name__}: {redact_secrets(str(clean_exc))}"
                )

        self._failures[snapshot_id] = AnalysisFailureRecord(
            snapshot_id=snapshot_id,
            repo_id=repo_id,
            stage=stage,
            error_type=type(exc).__name__,
            error_message=redact_secrets(str(exc)),
            cleanup_attempted=True,
            cleanup_succeeded=len(cleanup_errors) == 0,
            cleanup_errors=tuple(cleanup_errors),
        )

    def _require_ready_snapshot(self, snapshot_id: EntityId) -> Snapshot:
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
        if snapshot.status != SnapshotStatus.READY:
            raise SnapshotNotReadyError(
                "Snapshot is not ready for queries.",
                details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
            )
        return snapshot

    def get_failure_record(self, snapshot_id: EntityId) -> AnalysisFailureRecord | None:
        """Return recorded pipeline and cleanup diagnostics for a failed snapshot."""
        return self._failures.get(snapshot_id)

    def search(
        self,
        snapshot_id: EntityId,
        query: str,
        *,
        limit: int = 10,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        """Run hybrid retrieval strictly against a READY snapshot."""
        self._require_ready_snapshot(snapshot_id)
        return self._retriever.search(snapshot_id, query, limit, filters=filters)

    def get_graph(
        self,
        snapshot_id: EntityId,
        *,
        node_id: EntityId | None = None,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 200,
    ) -> GraphResult:
        """Query the dependency/call graph strictly for a READY snapshot."""
        self._require_ready_snapshot(snapshot_id)
        return self._graph_query.get_graph(
            snapshot_id, node_id=node_id, depth=depth, kind=kind, limit=limit
        )

    def get_neighbors(
        self,
        snapshot_id: EntityId,
        node_id: EntityId,
        *,
        depth: int = 1,
        kind: EdgeKind | None = None,
        limit: int = 50,
    ) -> GraphResult:
        """Query 1..depth graph neighbors strictly for a READY snapshot."""
        self._require_ready_snapshot(snapshot_id)
        return self._graph_query.get_neighbors(
            snapshot_id, node_id, depth=depth, kind=kind, limit=limit
        )

    def ask(
        self,
        snapshot_id: EntityId,
        question: str,
        *,
        history: Sequence[LLMMessage] | None = None,
    ) -> Answer:
        """Answer a grounded question against a READY snapshot using hybrid retrieval."""
        self._require_ready_snapshot(snapshot_id)
        return self._orchestrator.answer(snapshot_id, question, history=history)
