# `backend/app/api/routes/jobs.py`

## Purpose
Thin synchronous FastAPI router exposing `GET /api/v1/jobs/{job_id}` returning persisted `JobStatusResponse` (including `repo_id=None` and `snapshot_id=None` after completed repository deletions via Phase 05 `ON DELETE SET NULL`), raising `404 NotFoundError` for unknown job IDs.
