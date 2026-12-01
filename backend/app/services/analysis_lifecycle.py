"""Persistent analysis lifecycle service, bounded job worker, deletion, and startup recovery."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.contracts.models import (
    EntityId,
    FileCandidate,
    Job,
    JobKind,
    JobStage,
    JobStatus,
    RepoInput,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    new_entity_id,
)
from app.contracts.protocols import (
    Chunker,
    Embedder,
    GraphBuilder,
    KeywordIndex,
    LLMProvider,
    Parser,
    RepositoryReader,
    SummaryService,
    VectorIndex,
)
from app.core.errors import (
    AppError,
    BudgetExceededError,
    ErrorCode,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
    SnapshotNotReadyError,
    redact_secrets,
)
from app.graph.builder import StaticGraphBuilder
from app.ingestion.github import GitHubRepositoryReader, parse_public_github_url
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.reranker import Reranker
from app.services.analysis_engine import PARSER_VERSION_INTEGRATED, IntegratedAnalysisEngine
from app.services.snapshot_retriever import SnapshotAwareRetriever
from app.storage.postgres import PostgresStorageBundle

_PIPELINE_STAGE_TO_JOB_STAGE: dict[str, JobStage] = {
    "parsing": JobStage.PARSING,
    "chunking": JobStage.PARSING,
    "graphing": JobStage.GRAPHING,
    "persisting": JobStage.GRAPHING,
    "keyword_indexing": JobStage.EMBEDDING,
    "embedding": JobStage.EMBEDDING,
    "vector_indexing": JobStage.EMBEDDING,
    "finalizing": JobStage.FINALIZING,
}


class ConflictError(AppError):
    """Raised when a conflicting repository job or shutdown state blocks submission (HTTP 409)."""

    status_code = 409
    default_code = ErrorCode.CONFLICT


@dataclass(frozen=True)
class StartupRecoveryReport:
    """Summary returned by idempotent single-process startup recovery."""

    skipped_due_to_active_workers: bool
    interrupted_jobs_failed: int
    staging_snapshots_failed: tuple[EntityId, ...]
    deleting_snapshots_failed: int
    cleaned_derived_snapshots: tuple[EntityId, ...]
    hydrated_active_snapshots: tuple[EntityId, ...]
    cleanup_errors: tuple[str, ...]


def recover_on_startup(
    storage: PostgresStorageBundle,
    vector_index: VectorIndex,
    keyword_index: KeywordIndex,
    *,
    snapshot_retriever: SnapshotAwareRetriever | None = None,
    has_active_workers: Callable[[], bool] | None = None,
    warm_active_bm25: bool = False,
) -> StartupRecoveryReport:
    """Idempotently fail interrupted jobs and incomplete staging/deleting snapshots on startup.

    Active READY snapshots and repository ``active_snapshot_id`` pointers are preserved.
    When ``has_active_workers`` reports live in-process execution, recovery skips mutation to
    avoid interfering with running background tasks.
    """
    if has_active_workers is not None and has_active_workers():
        return StartupRecoveryReport(
            skipped_due_to_active_workers=True,
            interrupted_jobs_failed=0,
            staging_snapshots_failed=(),
            deleting_snapshots_failed=0,
            cleaned_derived_snapshots=(),
            hydrated_active_snapshots=(),
            cleanup_errors=(),
        )

    interrupted_jobs, staging_ids, failed_deleting = (
        storage.fail_incomplete_states_on_startup()
    )

    cleaned_derived: list[EntityId] = []
    cleanup_errors: list[str] = []
    for snapshot_id in staging_ids:
        snapshot_ok = True
        for label, cleaner in (
            ("vector_index", vector_index.delete_snapshot),
            ("keyword_index", keyword_index.delete_snapshot),
        ):
            try:
                cleaner(snapshot_id)
            except Exception as exc:
                snapshot_ok = False
                cleanup_errors.append(
                    f"{snapshot_id}:{label}:{type(exc).__name__}:{redact_secrets(str(exc))}"
                )
        if snapshot_retriever is not None:
            try:
                snapshot_retriever.evict(snapshot_id)
            except Exception as exc:
                snapshot_ok = False
                cleanup_errors.append(
                    f"{snapshot_id}:retriever:{type(exc).__name__}:{redact_secrets(str(exc))}"
                )
        if snapshot_ok:
            cleaned_derived.append(snapshot_id)

    hydrated_active: list[EntityId] = []
    if warm_active_bm25:
        for active_sid in storage.list_ready_active_snapshot_ids():
            if snapshot_retriever is not None:
                snapshot_retriever.ensure_bm25_ready(active_sid)
            else:
                chunks = storage.chunks.list_by_snapshot(active_sid)
                keyword_index.index_chunks(active_sid, chunks)
            hydrated_active.append(active_sid)

    return StartupRecoveryReport(
        skipped_due_to_active_workers=False,
        interrupted_jobs_failed=interrupted_jobs,
        staging_snapshots_failed=tuple(staging_ids),
        deleting_snapshots_failed=failed_deleting,
        cleaned_derived_snapshots=tuple(cleaned_derived),
        hydrated_active_snapshots=tuple(hydrated_active),
        cleanup_errors=tuple(cleanup_errors),
    )


class PostgresAnalysisService:
    """Single-process bounded worker coordinator implementing AnalysisService over PostgreSQL."""

    def __init__(
        self,
        *,
        storage: PostgresStorageBundle,
        local_reader: RepositoryReader | None = None,
        github_reader: GitHubRepositoryReader | RepositoryReader | None = None,
        embedder: Embedder,
        vector_index: VectorIndex,
        llm_provider: LLMProvider,
        parser: Parser | None = None,
        chunker: Chunker | None = None,
        graph_builder: GraphBuilder | None = None,
        keyword_index: KeywordIndex | None = None,
        reranker: Reranker | None = None,
        max_concurrent_jobs: int = 1,
        max_queued_jobs: int = 10,
        evict_superseded_bm25: bool = True,
        top_k: int = 8,
    ) -> None:
        if max_concurrent_jobs < 1:
            raise InvalidInputError("max_concurrent_jobs must be >= 1.")
        if max_queued_jobs < 1:
            raise InvalidInputError("max_queued_jobs must be >= 1.")

        self._storage = storage
        self._local_reader = local_reader
        self._github_reader = github_reader
        self._embedder = embedder
        self._vector_index = vector_index
        self._keyword_index: KeywordIndex = keyword_index or InMemoryBM25KeywordIndex()
        self._max_concurrent_jobs = max_concurrent_jobs
        self._max_queued_jobs = max_queued_jobs
        self._evict_superseded_bm25 = evict_superseded_bm25

        self._parser: Parser = parser or PythonASTParser()
        self._chunker: Chunker = chunker or SymbolAwareChunker()
        self._graph_builder: GraphBuilder = graph_builder or StaticGraphBuilder()
        self._llm_provider = llm_provider

        expander = GraphContextExpander(
            graph_query=storage.graphs,
            chunk_store=storage.chunks,
        )
        raw_hybrid = HybridRetriever(
            embedder=embedder,
            vector_index=vector_index,
            keyword_index=self._keyword_index,
            reranker=reranker,
            graph_expander=expander,
            file_store=storage.files,
            symbol_store=storage.symbols,
        )
        self._snapshot_retriever = SnapshotAwareRetriever(
            retriever=raw_hybrid,
            keyword_index=self._keyword_index,
            snapshots=storage.snapshots,
            chunks=storage.chunks,
        )

        # Kept lazily instantiated per source kind via IntegratedAnalysisEngine helper
        self._top_k = top_k
        self._reranker = reranker

        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrent_jobs,
            thread_name_prefix="codeintel-job",
        )
        self._closed = False
        self._queued_count = 0
        self._running_count = 0
        self._active_repo_ids: set[EntityId] = set()
        self._active_sources: set[tuple[str, str]] = set()
        self._active_report_snapshots: set[EntityId] = set()
        self._futures_by_job_id: dict[EntityId, Future[None]] = {}

    @property
    def retriever(self) -> SnapshotAwareRetriever:
        """Return the snapshot-isolated retriever with deterministic lazy BM25 rebuild."""
        return self._snapshot_retriever

    def has_active_workers(self) -> bool:
        """Return True if any background jobs are currently queued or executing in-process."""
        with self._lock:
            return (self._queued_count + self._running_count) > 0

    def shutdown(self, *, wait: bool = True) -> None:
        """Prevent new job submissions and gracefully shut down the bounded thread pool."""
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait, cancel_futures=False)

    def wait_for_job(self, job_id: EntityId, timeout: float | None = 30.0) -> Job:
        """Wait for an in-process job future (if tracked) and return latest authoritative Job."""
        with self._lock:
            future = self._futures_by_job_id.get(job_id)
        if future is not None:
            future.result(timeout=timeout)
        job = self._storage.jobs.get(job_id)
        if job is None:
            raise NotFoundError("Job not found.", details={"job_id": job_id})
        return job

    def submit(self, source: RepoInput, allow_external_llm: bool = False) -> Job:
        """Submit a bounded background ingestion job for a local or public GitHub repository."""
        repo_name, canonical_location, reader = self._prepare_source(source)
        source_key = (source.kind.value, canonical_location)
        now = datetime.now(UTC)

        with self._lock:
            self._ensure_open_locked()
            if source_key in self._active_sources:
                raise ConflictError(
                    "An active ingestion job is already queued or running for this source.",
                    details={"kind": source.kind.value, "location": canonical_location},
                )
            self._ensure_queue_capacity_locked()

            repo = self._storage.repositories.create(
                Repository(
                    id=new_entity_id(),
                    name=repo_name,
                    source_kind=source.kind,
                    source_location=canonical_location,
                    allow_external_llm=allow_external_llm,
                    active_snapshot_id=None,
                    created_at=now,
                )
            )
            try:
                job = self._storage.jobs.create(
                    Job(
                        id=new_entity_id(),
                        repo_id=repo.id,
                        snapshot_id=None,
                        kind=JobKind.INGEST,
                        status=JobStatus.QUEUED,
                        stage=JobStage.QUEUED,
                        progress=0.0,
                        created_at=now,
                        updated_at=now,
                    )
                )
            except Exception:
                self._storage.repositories.delete(repo.id)
                raise

            self._active_repo_ids.add(repo.id)
            self._active_sources.add(source_key)
            self._queued_count += 1
            future = self._executor.submit(
                self._run_analysis_worker,
                job.id,
                repo,
                reader,
                source_key,
            )
            self._futures_by_job_id[job.id] = future
            return job

    def reindex(self, repo_id: EntityId) -> Job:
        """Queue a fresh full-snapshot reindex without mutating existing READY snapshots."""
        with self._lock:
            self._ensure_open_locked()
            repo = self._storage.repositories.get(repo_id)
            if repo is None:
                raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

            if repo_id in self._active_repo_ids or self._storage.jobs.has_active_job(repo_id):
                raise ConflictError(
                    "A job is already queued or running for this repository.",
                    details={"repo_id": repo_id},
                )

            source = RepoInput(kind=repo.source_kind, location=repo.source_location)
            _name, _loc, reader = self._prepare_source(source)
            source_key = (repo.source_kind.value, repo.source_location)
            if source_key in self._active_sources:
                raise ConflictError(
                    "An active job is already running for this repository source.",
                    details={"repo_id": repo_id},
                )
            self._ensure_queue_capacity_locked()

            now = datetime.now(UTC)
            job = self._storage.jobs.create(
                Job(
                    id=new_entity_id(),
                    repo_id=repo.id,
                    snapshot_id=None,
                    kind=JobKind.REINDEX,
                    status=JobStatus.QUEUED,
                    stage=JobStage.QUEUED,
                    progress=0.0,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._active_repo_ids.add(repo.id)
            self._active_sources.add(source_key)
            self._queued_count += 1
            future = self._executor.submit(
                self._run_analysis_worker,
                job.id,
                repo,
                reader,
                source_key,
            )
            self._futures_by_job_id[job.id] = future
            return job

    def delete_repository(self, repo_id: EntityId) -> Job:
        """Queue an asynchronous repository and derived-index deletion job."""
        with self._lock:
            self._ensure_open_locked()
            repo = self._storage.repositories.get(repo_id)
            if repo is None:
                raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

            if repo_id in self._active_repo_ids or self._storage.jobs.has_active_job(repo_id):
                raise ConflictError(
                    "Cannot delete repository while another job is queued or running.",
                    details={"repo_id": repo_id},
                )
            self._ensure_queue_capacity_locked()

            source_key = (repo.source_kind.value, repo.source_location)
            now = datetime.now(UTC)
            job = self._storage.jobs.create(
                Job(
                    id=new_entity_id(),
                    repo_id=repo.id,
                    snapshot_id=None,
                    kind=JobKind.DELETE,
                    status=JobStatus.QUEUED,
                    stage=JobStage.DELETING,
                    progress=0.0,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._active_repo_ids.add(repo.id)
            self._active_sources.add(source_key)
            self._queued_count += 1
            future = self._executor.submit(
                self._run_delete_worker,
                job.id,
                repo.id,
                source_key,
            )
            self._futures_by_job_id[job.id] = future
            return job

    def submit_report(self, snapshot_id: EntityId, summary_service: SummaryService) -> Job:
        """Queue a bounded background architecture report generation job for a READY snapshot."""
        with self._lock:
            self._ensure_open_locked()
            snapshot = self._storage.snapshots.get(snapshot_id)
            if snapshot is None:
                raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
            if snapshot.status != SnapshotStatus.READY:
                raise SnapshotNotReadyError(
                    "Snapshot is not ready for report generation.",
                    details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
                )

            repo = self._storage.repositories.get(snapshot.repo_id)
            if repo is None:
                raise NotFoundError("Repository not found.", details={"repo_id": snapshot.repo_id})
            if not repo.allow_external_llm:
                raise ProviderUnavailableError(
                    "External LLM access is not permitted for this repository.",
                    details={"repo_id": repo.id},
                )

            if snapshot_id in self._active_report_snapshots:
                raise ConflictError(
                    "A report generation job is already queued or running for this snapshot.",
                    details={"snapshot_id": snapshot_id},
                )
            if repo.id in self._active_repo_ids or self._storage.jobs.has_active_job(repo.id):
                raise ConflictError(
                    "Cannot generate report while another repository job is queued or running.",
                    details={"repo_id": repo.id},
                )
            self._ensure_queue_capacity_locked()

            now = datetime.now(UTC)
            job = self._storage.jobs.create(
                Job(
                    id=new_entity_id(),
                    repo_id=repo.id,
                    snapshot_id=snapshot_id,
                    kind=JobKind.REPORT,
                    status=JobStatus.QUEUED,
                    stage=JobStage.REPORTING,
                    progress=0.0,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._active_repo_ids.add(repo.id)
            self._active_report_snapshots.add(snapshot_id)
            self._queued_count += 1
            future = self._executor.submit(
                self._run_report_worker,
                job.id,
                repo.id,
                snapshot_id,
                summary_service,
            )
            self._futures_by_job_id[job.id] = future
            return job

    def _ensure_open_locked(self) -> None:
        if self._closed:
            raise ConflictError("Analysis service has been shut down and rejects new jobs.")

    def _ensure_queue_capacity_locked(self) -> None:
        if self._queued_count >= self._max_queued_jobs:
            raise BudgetExceededError(
                "Background job queue capacity exceeded.",
                details={"max_queued_jobs": self._max_queued_jobs},
            )

    def _prepare_source(self, source: RepoInput) -> tuple[str, str, RepositoryReader]:
        if source.kind == RepoSourceKind.LOCAL:
            if self._local_reader is None:
                raise InvalidInputError("Local repository reader is not configured.")
            cleaned = source.location.strip()
            name = Path(cleaned.rstrip("/\\")).name or "local-repo"
            return name, cleaned, self._local_reader

        if self._github_reader is None:
            raise InvalidInputError("GitHub repository reader is not configured.")
        coords = parse_public_github_url(source.location)
        return f"{coords.owner}/{coords.repo}", coords.canonical_url, self._github_reader

    def _transition_to_running(self) -> None:
        with self._lock:
            self._queued_count = max(0, self._queued_count - 1)
            self._running_count += 1

    def _finish_worker_slot(
        self, repo_id: EntityId, source_key: tuple[str, str]
    ) -> None:
        with self._lock:
            self._running_count = max(0, self._running_count - 1)
            self._active_repo_ids.discard(repo_id)
            self._active_sources.discard(source_key)

    def _build_engine(self, reader: RepositoryReader) -> IntegratedAnalysisEngine:
        return IntegratedAnalysisEngine(
            reader=reader,
            parser=self._parser,
            chunker=self._chunker,
            graph_builder=self._graph_builder,
            graph_query=self._storage.graphs,
            embedder=self._embedder,
            vector_index=self._vector_index,
            keyword_index=self._keyword_index,
            llm_provider=self._llm_provider,
            repositories=self._storage.repositories,
            snapshots=self._storage.snapshots,
            files=self._storage.files,
            symbols=self._storage.symbols,
            graphs=self._storage.graphs,
            chunks=self._storage.chunks,
            retriever=self._snapshot_retriever,
            top_k=self._top_k,
        )

    def _run_analysis_worker(
        self,
        job_id: EntityId,
        repo: Repository,
        reader: RepositoryReader,
        source_key: tuple[str, str],
    ) -> None:
        self._transition_to_running()
        current_stage = JobStage.VALIDATING
        snapshot_id: EntityId | None = None
        previous_active_snapshot_id = repo.active_snapshot_id

        try:
            self._storage.jobs.update_progress(
                job_id, JobStatus.RUNNING, JobStage.VALIDATING, progress=0.05
            )
            source = RepoInput(kind=repo.source_kind, location=repo.source_location)

            current_stage = JobStage.FETCHING
            self._storage.jobs.update_progress(
                job_id, JobStatus.RUNNING, JobStage.FETCHING, progress=0.15
            )
            candidates, resolved_revision = self._fetch_with_revision(reader, source)

            now = datetime.now(UTC)
            normalize = bool(getattr(self._embedder, "normalize", True))
            staging_snapshot = self._storage.snapshots.create(
                Snapshot(
                    id=new_entity_id(),
                    repo_id=repo.id,
                    revision=resolved_revision,
                    status=SnapshotStatus.STAGING,
                    parser_version=PARSER_VERSION_INTEGRATED,
                    embedding_model=self._embedder.model_name,
                    embedding_model_revision=self._embedder.model_revision,
                    embedding_dimension=self._embedder.dimension,
                    embedding_normalize=normalize,
                    created_at=now,
                )
            )
            snapshot_id = staging_snapshot.id
            self._storage.jobs.attach_snapshot(job_id, snapshot_id)

            engine = self._build_engine(reader)

            def _on_stage(stage_name: str, progress: float) -> None:
                nonlocal current_stage
                mapped = _PIPELINE_STAGE_TO_JOB_STAGE.get(stage_name, current_stage)
                current_stage = mapped
                self._storage.jobs.update_progress(
                    job_id, JobStatus.RUNNING, mapped, progress=progress
                )

            result = engine.analyze_candidates_for_snapshot(
                repo, staging_snapshot, candidates, on_stage=_on_stage
            )
            self._snapshot_retriever.mark_hydrated(result.snapshot.id)

            if (
                self._evict_superseded_bm25
                and previous_active_snapshot_id is not None
                and previous_active_snapshot_id != result.snapshot.id
            ):
                self._snapshot_retriever.evict(previous_active_snapshot_id)

            self._storage.jobs.update_progress(
                job_id,
                JobStatus.SUCCEEDED,
                JobStage.FINALIZING,
                progress=1.0,
            )
        except Exception as exc:
            error_code = (
                exc.code.value if isinstance(exc, AppError) else ErrorCode.INTERNAL_ERROR.value
            )
            message = redact_secrets(f"{type(exc).__name__}: {exc}")
            if snapshot_id is not None:
                # Ensure any partial derived state is purged cleanly on failure.
                try:
                    if self._storage.snapshots.get(snapshot_id) is not None:
                        snap = self._storage.snapshots.get(snapshot_id)
                        if snap is not None and snap.status != SnapshotStatus.FAILED:
                            self._storage.snapshots.update_status(
                                snapshot_id, SnapshotStatus.FAILED
                            )
                except Exception:
                    pass
                try:
                    self._vector_index.delete_snapshot(snapshot_id)
                except Exception:
                    pass
                try:
                    self._snapshot_retriever.evict(snapshot_id)
                except Exception:
                    pass
            try:
                self._storage.jobs.update_progress(
                    job_id,
                    JobStatus.FAILED,
                    current_stage,
                    error_code=error_code,
                    error_message=message,
                )
            except Exception:
                pass
        finally:
            self._finish_worker_slot(repo.id, source_key)

    def _fetch_with_revision(
        self, reader: RepositoryReader, source: RepoInput
    ) -> tuple[Sequence[FileCandidate], str]:
        if isinstance(reader, GitHubRepositoryReader):
            revision, candidates = reader.read_with_revision(source)
            return candidates, revision
        candidates = list(reader.read(source))
        digest = hashlib.sha256(
            "|".join(f"{c.path}:{c.content_hash}" for c in candidates).encode("utf-8")
        ).hexdigest()[:16]
        return candidates, f"local-{digest}"

    def _run_delete_worker(
        self,
        job_id: EntityId,
        repo_id: EntityId,
        source_key: tuple[str, str],
    ) -> None:
        self._transition_to_running()
        try:
            self._storage.jobs.update_progress(
                job_id, JobStatus.RUNNING, JobStage.DELETING, progress=0.10
            )
            snapshot_ids = self._storage.prepare_repository_deletion(repo_id)

            total_snaps = max(1, len(snapshot_ids))
            for idx, sid in enumerate(snapshot_ids, start=1):
                self._vector_index.delete_snapshot(sid)
                self._snapshot_retriever.evict(sid)
                progress = 0.10 + (0.75 * (idx / total_snaps))
                self._storage.jobs.update_progress(
                    job_id, JobStatus.RUNNING, JobStage.DELETING, progress=progress
                )

            # Atomically update Job SUCCEEDED + DELETE repository (ON DELETE SET NULL keeps Job).
            self._storage.complete_repository_deletion(repo_id, job_id)
        except Exception as exc:
            error_code = (
                exc.code.value if isinstance(exc, AppError) else ErrorCode.INTERNAL_ERROR.value
            )
            message = redact_secrets(f"{type(exc).__name__}: {exc}")
            try:
                self._storage.jobs.update_progress(
                    job_id,
                    JobStatus.FAILED,
                    JobStage.DELETING,
                    error_code=error_code,
                    error_message=message,
                )
            except Exception:
                pass
        finally:
            self._finish_worker_slot(repo_id, source_key)

    def _run_report_worker(
        self,
        job_id: EntityId,
        repo_id: EntityId,
        snapshot_id: EntityId,
        summary_service: SummaryService,
    ) -> None:
        self._transition_to_running()
        try:
            self._storage.jobs.update_progress(
                job_id, JobStatus.RUNNING, JobStage.REPORTING, progress=0.10
            )
            summary_service.generate(snapshot_id)
            self._storage.jobs.update_progress(
                job_id, JobStatus.SUCCEEDED, JobStage.REPORTING, progress=1.0
            )
        except Exception as exc:
            error_code = (
                exc.code.value
                if isinstance(exc, AppError)
                else ErrorCode.PROVIDER_UNAVAILABLE.value
            )
            message = redact_secrets(f"{type(exc).__name__}: {exc}")
            try:
                self._storage.jobs.update_progress(
                    job_id,
                    JobStatus.FAILED,
                    JobStage.REPORTING,
                    error_code=error_code,
                    error_message=message,
                )
            except Exception:
                pass
        finally:
            with self._lock:
                self._running_count = max(0, self._running_count - 1)
                self._active_repo_ids.discard(repo_id)
                self._active_report_snapshots.discard(snapshot_id)
