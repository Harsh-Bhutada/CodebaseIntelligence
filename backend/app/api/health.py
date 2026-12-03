"""Health check router for /api/v1/health without leaking secrets."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.schemas import DependencyState, HealthDependencies, HealthResponse
from app.core.config import Settings, get_settings

ReadinessProbe = Callable[[Settings], DependencyState]

router = APIRouter(tags=["health"])


def default_database_probe(settings: Settings) -> DependencyState:
    """Report database readiness conservatively without claiming unverified readiness."""
    if not settings.database_url.get_secret_value().strip():
        return DependencyState.NOT_CONFIGURED
    # Phase 00 does not require or verify a live PostgreSQL pool by default.
    return DependencyState.UNAVAILABLE


def default_vector_store_probe(settings: Settings) -> DependencyState:
    """Report vector store readiness conservatively until Chroma is initialized in Phase 01+."""
    if not settings.chroma_persist_dir.strip():
        return DependencyState.NOT_CONFIGURED
    return DependencyState.UNAVAILABLE


def default_llm_provider_probe(settings: Settings) -> DependencyState:
    """Report external LLM readiness without sending network requests or exposing keys."""
    if not settings.allow_external_llm:
        return DependencyState.NOT_CONFIGURED
    if settings.llm_provider == "openai_compatible":
        if not (
            settings.llm_base_url.strip()
            and settings.llm_api_key.get_secret_value().strip()
            and (settings.llm_model.strip() or settings.groq_model.strip())
        ):
            return DependencyState.NOT_CONFIGURED
        return DependencyState.UNAVAILABLE
    if not settings.groq_api_key.get_secret_value().strip():
        return DependencyState.NOT_CONFIGURED
    return DependencyState.UNAVAILABLE


def _get_app_settings(request: Request) -> Settings:
    """Resolve Settings attached to app.state or fall back to global settings."""
    state_settings = getattr(request.app.state, "settings", None)
    if isinstance(state_settings, Settings):
        return state_settings
    return get_settings()


def _resolve_probe(
    request: Request, attr_name: str, default_probe: ReadinessProbe
) -> ReadinessProbe:
    probe = getattr(request.app.state, attr_name, None)
    if callable(probe):
        return probe  # type: ignore[no-any-return]
    return default_probe


@router.get("/health", response_model=HealthResponse, summary="Service and dependency health")
def get_health(
    request: Request,
    settings: Annotated[Settings, Depends(_get_app_settings)],
) -> HealthResponse:
    """Return service metadata and accurate dependency readiness states."""
    db_probe = _resolve_probe(request, "database_probe", default_database_probe)
    vector_probe = _resolve_probe(request, "vector_store_probe", default_vector_store_probe)
    llm_probe = _resolve_probe(request, "llm_provider_probe", default_llm_provider_probe)

    dependencies = HealthDependencies(
        database=db_probe(settings),
        vector_store=vector_probe(settings),
        llm_provider=llm_probe(settings),
    )
    overall_status = (
        "ok"
        if dependencies.database == DependencyState.READY
        and dependencies.vector_store == DependencyState.READY
        else "degraded"
    )
    return HealthResponse(
        status=overall_status,
        version=settings.app_version,
        environment=settings.app_env,
        dependencies=dependencies,
    )
