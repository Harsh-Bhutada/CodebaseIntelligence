"""Thin FastAPI routes for repository submission, listing, reindexing, and deletion."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_analysis_service, get_storage
from app.api.schemas import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    CreateRepositoryRequest,
    PaginatedResponse,
    RepositoryDetailResponse,
    RepositoryJobAcceptedResponse,
    RepositorySummaryResponse,
    SnapshotSummaryResponse,
)
from app.contracts.models import EntityId, Repository, Snapshot
from app.core.errors import NotFoundError
from app.services.analysis_lifecycle import PostgresAnalysisService
from app.storage.postgres import PostgresStorageBundle

router = APIRouter(prefix="/repositories", tags=["repositories"])


def _to_repo_summary(repo: Repository) -> RepositorySummaryResponse:
    return RepositorySummaryResponse(
        id=repo.id,
        name=repo.name,
        source_kind=repo.source_kind,
        source_location=repo.source_location,
        allow_external_llm=repo.allow_external_llm,
        active_snapshot_id=repo.active_snapshot_id,
        created_at=repo.created_at,
    )


def _to_snapshot_summary(snapshot: Snapshot) -> SnapshotSummaryResponse:
    return SnapshotSummaryResponse(
        id=snapshot.id,
        repo_id=snapshot.repo_id,
        revision=snapshot.revision,
        status=snapshot.status,
        parser_version=snapshot.parser_version,
        embedding_model=snapshot.embedding_model,
        embedding_model_revision=snapshot.embedding_model_revision,
        embedding_dimension=snapshot.embedding_dimension,
        embedding_normalize=snapshot.embedding_normalize,
        created_at=snapshot.created_at,
    )


@router.post(
    "",
    status_code=202,
    response_model=RepositoryJobAcceptedResponse,
    summary="Submit a local directory or public GitHub repository for analysis",
)
def create_repository(
    payload: CreateRepositoryRequest,
    analysis_service: Annotated[PostgresAnalysisService, Depends(get_analysis_service)],
) -> RepositoryJobAcceptedResponse:
    """Validate repository source input and queue a background ingestion job."""
    job = analysis_service.submit(
        payload.source,
        allow_external_llm=payload.allow_external_llm,
    )
    if job.repo_id is None:
        raise NotFoundError("Created repository identifier missing from queued job.")
    return RepositoryJobAcceptedResponse(
        repo_id=job.repo_id,
        snapshot_id=job.snapshot_id,
        job_id=job.id,
    )


@router.get(
    "",
    response_model=PaginatedResponse[RepositorySummaryResponse],
    summary="List repositories with limit/offset pagination",
)
def list_repositories(
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[RepositorySummaryResponse]:
    """Return paginated repository summaries ordered deterministically."""
    items, total = storage.repositories.list_paginated(limit=limit, offset=offset)
    return PaginatedResponse[RepositorySummaryResponse](
        items=[_to_repo_summary(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{repo_id}",
    response_model=RepositoryDetailResponse,
    summary="Fetch repository metadata and active snapshot details",
)
def get_repository(
    repo_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
) -> RepositoryDetailResponse:
    """Return repository metadata together with its active snapshot summary when present."""
    repo = storage.repositories.get(repo_id)
    if repo is None:
        raise NotFoundError("Repository not found.", details={"repo_id": repo_id})

    active_snapshot = (
        storage.snapshots.get(repo.active_snapshot_id)
        if repo.active_snapshot_id is not None
        else None
    )
    return RepositoryDetailResponse(
        id=repo.id,
        name=repo.name,
        source_kind=repo.source_kind,
        source_location=repo.source_location,
        allow_external_llm=repo.allow_external_llm,
        active_snapshot_id=repo.active_snapshot_id,
        created_at=repo.created_at,
        active_snapshot=(
            _to_snapshot_summary(active_snapshot) if active_snapshot is not None else None
        ),
    )


@router.post(
    "/{repo_id}/reindex",
    status_code=202,
    response_model=RepositoryJobAcceptedResponse,
    summary="Queue a background reindex job for an existing repository",
)
def reindex_repository(
    repo_id: EntityId,
    analysis_service: Annotated[PostgresAnalysisService, Depends(get_analysis_service)],
) -> RepositoryJobAcceptedResponse:
    """Trigger fresh snapshot analysis while keeping any active READY snapshot intact."""
    job = analysis_service.reindex(repo_id)
    return RepositoryJobAcceptedResponse(
        repo_id=repo_id,
        snapshot_id=job.snapshot_id,
        job_id=job.id,
    )


@router.delete(
    "/{repo_id}",
    status_code=202,
    response_model=RepositoryJobAcceptedResponse,
    summary="Queue repository and derived-index deletion",
)
def delete_repository(
    repo_id: EntityId,
    analysis_service: Annotated[PostgresAnalysisService, Depends(get_analysis_service)],
) -> RepositoryJobAcceptedResponse:
    """Queue asynchronous deletion of repository metadata, snapshots, and vector/keyword state."""
    job = analysis_service.delete_repository(repo_id)
    return RepositoryJobAcceptedResponse(
        repo_id=repo_id,
        snapshot_id=job.snapshot_id,
        job_id=job.id,
    )
