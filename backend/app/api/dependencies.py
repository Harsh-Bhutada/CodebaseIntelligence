"""Centralized composition root and FastAPI dependency providers for /api/v1."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import Engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.api.schemas import DependencyState
from app.contracts.protocols import Embedder, LLMProvider, RepositoryReader, VectorIndex
from app.core.config import Settings, get_settings
from app.core.errors import ProviderUnavailableError, redact_secrets
from app.ingestion.github import GitHubRepositoryReader
from app.ingestion.local import LocalRepositoryReader
from app.intelligence.orchestrator import ToolCallingOrchestrator
from app.intelligence.reporter import HierarchicalSummaryService
from app.llm.groq_provider import GroqLLMProvider
from app.llm.openai_compatible import OpenAICompatibleLLMProvider
from app.retrieval.embedder import LocalSentenceTransformerEmbedder
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.analysis_lifecycle import PostgresAnalysisService
from app.services.snapshot_retriever import SnapshotAwareRetriever
from app.storage.database import (
    check_engine_connectivity,
    create_db_engine,
    create_session_factory,
    postgres_database_probe,
)
from app.storage.postgres import PostgresStorageBundle

_REQUIRED_SCHEMA_TABLES: tuple[str, ...] = (
    "repositories",
    "snapshots",
    "jobs",
    "files",
    "symbols",
    "chunks",
    "reports",
)


@dataclass
class AppContainer:
    """Application-level shared infrastructure and wired service singletons."""

    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    storage: PostgresStorageBundle
    vector_index: VectorIndex
    embedder: Embedder
    llm_provider: LLMProvider
    keyword_index: InMemoryBM25KeywordIndex
    analysis_service: PostgresAnalysisService
    retriever: SnapshotAwareRetriever
    orchestrator: ToolCallingOrchestrator
    summary_service: HierarchicalSummaryService
    owns_engine: bool = True


def _verify_database_schema_ready(engine: Engine) -> None:
    """Confirm live DB reachability and Alembic schema presence without running migrations."""
    if not check_engine_connectivity(engine):
        raise ProviderUnavailableError("PostgreSQL database is unreachable.")

    try:
        inspector = inspect(engine)
        existing_tables = set(inspector.get_table_names())
    except Exception as exc:
        raise ProviderUnavailableError(
            f"Unable to inspect database schema readiness: {type(exc).__name__}"
        ) from exc

    missing = [table for table in _REQUIRED_SCHEMA_TABLES if table not in existing_tables]
    if missing:
        raise ProviderUnavailableError(
            "PostgreSQL schema is not initialized. Run 'alembic upgrade head' before starting.",
            details={"missing_tables": missing},
        )


def _close_quietly(obj: object | None) -> None:
    if obj is None:
        return
    close_fn = getattr(obj, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception:
            pass
    internal_client = getattr(obj, "_client", None)
    client_close = getattr(internal_client, "close", None) if internal_client is not None else None
    if callable(client_close):
        try:
            client_close()
        except Exception:
            pass


def resolve_active_llm_model(settings: Settings) -> str:
    """Return configured external model name for the active LLM provider."""
    if settings.llm_provider == "openai_compatible":
        return settings.llm_model.strip() or settings.groq_model.strip()
    return settings.groq_model.strip()


def is_external_llm_configured(settings: Settings) -> bool:
    """Return True when global consent and active provider credentials are set."""
    if not settings.allow_external_llm:
        return False
    if settings.llm_provider == "openai_compatible":
        return bool(
            settings.llm_base_url.strip()
            and settings.llm_api_key.get_secret_value().strip()
            and resolve_active_llm_model(settings)
        )
    return bool(settings.groq_api_key.get_secret_value().strip() and settings.groq_model.strip())


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate the configured consent-gated external LLM provider."""
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLMProvider(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=resolve_active_llm_model(settings),
            allow_external_llm=settings.allow_external_llm,
            timeout_seconds=settings.provider_timeout_seconds,
            max_tokens=settings.llm_max_output_tokens,
            max_retries=settings.llm_max_retries,
            max_retry_delay_seconds=float(settings.llm_max_retry_delay_seconds),
        )
    return GroqLLMProvider(
        api_key=settings.groq_api_key.get_secret_value(),
        model=settings.groq_model,
        allow_external_llm=settings.allow_external_llm,
        timeout_seconds=settings.provider_timeout_seconds,
        max_tokens=settings.llm_max_output_tokens,
        max_retries=settings.llm_max_retries,
        max_retry_delay_seconds=float(settings.llm_max_retry_delay_seconds),
    )


def build_container(
    settings: Settings,
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    vector_index: VectorIndex | None = None,
    embedder: Embedder | None = None,
    llm_provider: LLMProvider | None = None,
    local_reader: RepositoryReader | None = None,
    github_reader: GitHubRepositoryReader | RepositoryReader | None = None,
    owns_engine: bool | None = None,
) -> AppContainer:
    """Compose application storage, retrieval, analysis workers, and intelligence services."""
    resolved_owns_engine = owns_engine if owns_engine is not None else (engine is None)
    engine_to_cleanup: Engine | None = None
    created_llm: LLMProvider | None = None
    created_analysis: PostgresAnalysisService | None = None

    try:
        resolved_engine = engine
        if resolved_engine is None:
            resolved_engine = create_db_engine(
                settings.database_url.get_secret_value(),
                pool_size=settings.db_pool_size,
                max_overflow=settings.db_max_overflow,
            )
        if resolved_owns_engine:
            engine_to_cleanup = resolved_engine

        _verify_database_schema_ready(resolved_engine)
        resolved_session_factory = session_factory or create_session_factory(resolved_engine)
        storage = PostgresStorageBundle(
            engine=resolved_engine,
            session_factory=resolved_session_factory,
        )

        resolved_vector_index = vector_index
        if resolved_vector_index is None:
            resolved_vector_index = ChromaVectorIndex(
                persist_dir=settings.chroma_persist_dir,
                collection_name=f"{settings.chroma_collection_prefix}_chunks",
            )

        resolved_embedder = embedder
        if resolved_embedder is None:
            resolved_embedder = LocalSentenceTransformerEmbedder(
                model_name=settings.embedding_model,
                expected_dimension=settings.embedding_dimension,
                model_revision=settings.embedding_model_revision,
                normalize=settings.embedding_normalize,
                device=settings.embedding_device,
            )

        resolved_llm = llm_provider
        if resolved_llm is None:
            resolved_llm = build_llm_provider(settings)
            created_llm = resolved_llm

        resolved_local_reader = local_reader
        if resolved_local_reader is None:
            resolved_local_reader = LocalRepositoryReader(
                allowed_roots=settings.allowed_local_roots,
                max_files=settings.max_files,
                max_file_bytes=settings.max_file_bytes,
                max_total_bytes=settings.max_total_bytes,
            )

        resolved_github_reader = github_reader
        if resolved_github_reader is None:
            resolved_github_reader = GitHubRepositoryReader(
                max_files=settings.max_files,
                max_file_bytes=settings.max_file_bytes,
                max_total_bytes=settings.max_total_bytes,
                max_archive_bytes=settings.github_max_archive_bytes,
                request_timeout_seconds=settings.github_request_timeout_seconds,
            )

        keyword_index = InMemoryBM25KeywordIndex()
        analysis_service = PostgresAnalysisService(
            storage=storage,
            local_reader=resolved_local_reader,
            github_reader=resolved_github_reader,
            embedder=resolved_embedder,
            vector_index=resolved_vector_index,
            llm_provider=resolved_llm,
            keyword_index=keyword_index,
            max_concurrent_jobs=settings.max_concurrent_jobs,
            max_queued_jobs=settings.max_queued_jobs,
            top_k=settings.default_search_hits,
        )
        created_analysis = analysis_service

        # Share exact SnapshotAwareRetriever and BM25 index between analysis, search, and Q&A.
        shared_retriever = analysis_service.retriever

        orchestrator = ToolCallingOrchestrator(
            repositories=storage.repositories,
            snapshots=storage.snapshots,
            retriever=shared_retriever,
            files=storage.files,
            symbols=storage.symbols,
            graph_query=storage.graphs,
            chunks=storage.chunks,
            summaries=storage.summaries,
            llm_provider=resolved_llm,
            max_tool_rounds=settings.max_tool_rounds,
            max_tool_calls_per_turn=settings.max_tool_calls_per_turn,
            max_consecutive_invalid_tool_calls=settings.max_consecutive_invalid_tool_calls,
            max_tool_response_chars=settings.max_tool_response_chars,
            max_context_chars=settings.max_qa_context_chars,
            max_turn_tokens=settings.max_qa_turn_tokens,
            max_history_messages=settings.max_chat_history_messages,
            max_history_message_chars=settings.max_chat_message_chars,
        )

        summary_service = HierarchicalSummaryService(
            repositories=storage.repositories,
            snapshots=storage.snapshots,
            files=storage.files,
            symbols=storage.symbols,
            chunks=storage.chunks,
            graph_query=storage.graphs,
            summaries=storage.summaries,
            reports=storage.reports,
            llm_provider=resolved_llm,
            model_name=resolve_active_llm_model(settings),
            prompt_version=settings.summary_prompt_version,
            max_summary_batch_chars=settings.max_summary_batch_chars,
            max_summary_llm_calls=settings.max_summary_llm_calls,
            max_summary_total_tokens=settings.max_summary_total_tokens,
        )

        return AppContainer(
            settings=settings,
            engine=resolved_engine,
            session_factory=resolved_session_factory,
            storage=storage,
            vector_index=resolved_vector_index,
            embedder=resolved_embedder,
            llm_provider=resolved_llm,
            keyword_index=keyword_index,
            analysis_service=analysis_service,
            retriever=shared_retriever,
            orchestrator=orchestrator,
            summary_service=summary_service,
            owns_engine=resolved_owns_engine,
        )
    except Exception:
        if created_analysis is not None:
            try:
                created_analysis.shutdown(wait=True)
            except Exception:
                pass
        _close_quietly(created_llm)
        if engine_to_cleanup is not None and resolved_owns_engine:
            try:
                engine_to_cleanup.dispose()
            except Exception:
                pass
        raise


def shutdown_container(container: AppContainer) -> None:
    """Drain bounded worker threads cleanly before disposing database and provider clients."""
    try:
        container.analysis_service.shutdown(wait=True)
    finally:
        _close_quietly(container.llm_provider)
        if container.owns_engine:
            container.engine.dispose()


def get_app_settings(request: Request) -> Settings:
    """Resolve Settings attached to app.state."""
    state_settings = getattr(request.app.state, "settings", None)
    if isinstance(state_settings, Settings):
        return state_settings
    return get_settings()


def get_container(request: Request) -> AppContainer:
    """Return initialized AppContainer or raise 503 if storage setup is unavailable."""
    container = getattr(request.app.state, "container", None)
    if isinstance(container, AppContainer):
        return container

    startup_error = getattr(request.app.state, "startup_error", None)
    details = {"reason": startup_error} if isinstance(startup_error, str) and startup_error else {}
    raise ProviderUnavailableError(
        "Backend services and storage are not initialized.",
        details=details,
    )


def get_storage(request: Request) -> PostgresStorageBundle:
    """Provide initialized PostgresStorageBundle to thin route handlers."""
    return get_container(request).storage


def get_analysis_service(request: Request) -> PostgresAnalysisService:
    """Provide initialized PostgresAnalysisService to repository/report mutation routes."""
    return get_container(request).analysis_service


def get_retriever(request: Request) -> SnapshotAwareRetriever:
    """Provide shared SnapshotAwareRetriever to search handlers."""
    return get_container(request).retriever


def get_orchestrator(request: Request) -> ToolCallingOrchestrator:
    """Provide ToolCallingOrchestrator to grounded chat handlers."""
    return get_container(request).orchestrator


def get_summary_service(request: Request) -> HierarchicalSummaryService:
    """Provide HierarchicalSummaryService to report generation routes."""
    return get_container(request).summary_service


def make_database_probe(
    request_or_container_getter: Callable[[], AppContainer | None],
) -> Callable[[Settings], DependencyState]:
    """Build lightweight database readiness probe bound to active AppContainer or settings."""

    def _probe(settings: Settings) -> DependencyState:
        if not settings.database_url.get_secret_value().strip():
            return DependencyState.NOT_CONFIGURED
        container = request_or_container_getter()
        if container is None:
            return DependencyState.UNAVAILABLE
        if check_engine_connectivity(container.engine):
            return DependencyState.READY
        return postgres_database_probe(settings)

    return _probe


def make_vector_store_probe(
    request_or_container_getter: Callable[[], AppContainer | None],
) -> Callable[[Settings], DependencyState]:
    """Build non-mutating vector store probe reporting initialized Chroma readiness."""

    def _probe(settings: Settings) -> DependencyState:
        if not settings.chroma_persist_dir.strip():
            return DependencyState.NOT_CONFIGURED
        container = request_or_container_getter()
        if container is None:
            return DependencyState.UNAVAILABLE
        return DependencyState.READY

    return _probe


def make_llm_provider_probe(
    request_or_container_getter: Callable[[], AppContainer | None],
) -> Callable[[Settings], DependencyState]:
    """Build passive external LLM readiness probe without sending network requests."""

    def _probe(settings: Settings) -> DependencyState:
        if not is_external_llm_configured(settings):
            return DependencyState.NOT_CONFIGURED
        container = request_or_container_getter()
        if container is None:
            return DependencyState.UNAVAILABLE
        return DependencyState.READY

    return _probe


def format_sanitized_startup_error(exc: Exception, settings: Settings) -> str:
    """Format startup exception safely with all configured secrets redacted."""
    return redact_secrets(
        f"{type(exc).__name__}: {exc}",
        extra_secrets=settings.secret_values(),
    )
