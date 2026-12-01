"""Thin FastAPI route for background job status polling."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_storage
from app.api.schemas import JobStatusResponse
from app.contracts.models import EntityId
from app.core.errors import NotFoundError
from app.storage.postgres import PostgresStorageBundle

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get(
    "/{job_id}",
    response_model=JobStatusResponse,
    summary="Retrieve persisted status, stage, and progress for a background job",
)
def get_job_status(
    job_id: EntityId,
    storage: Annotated[PostgresStorageBundle, Depends(get_storage)],
) -> JobStatusResponse:
    """Return authoritative job status, preserving repo_id=None after detached deletions."""
    job = storage.jobs.get(job_id)
    if job is None:
        raise NotFoundError("Background job not found.", details={"job_id": job_id})

    return JobStatusResponse(
        id=job.id,
        repo_id=job.repo_id,
        snapshot_id=job.snapshot_id,
        kind=job.kind,
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        error_code=job.error_code,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )
