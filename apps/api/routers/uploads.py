"""
POST /api/v1/jobs — the only endpoint that touches an upload. Never
blocks on processing: validates, sanitizes, persists, creates a job
record, enqueues, and returns 202. The processing engine is never
imported here, or anywhere else under apps/api.

Renamed from the original POST /v1/scan during the apps/+packages/
restructuring, to match the documented /api/v1/jobs contract (Build
Phase Prompts, Phase 3) — a resource-oriented "create a job" route
rather than an action-oriented "/scan" verb.
"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile

from packages.security.validation import ValidationError, validate_upload

from ..dependencies import get_service, get_tenant_id
from ..schemas.job import JobCreateResponse
from ..services.job_service import JobService

router = APIRouter(prefix="/api/v1", tags=["jobs"])


@router.post("/jobs", response_model=JobCreateResponse, status_code=202)
async def create_job(
    file: UploadFile,
    tenant_id: str = Depends(get_tenant_id),
    service: JobService = Depends(get_service),
) -> JobCreateResponse:
    image_bytes = await file.read()

    try:
        validate_upload(image_bytes, file.content_type)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    job = service.create_job(
        tenant_id=tenant_id,
        image_bytes=image_bytes,
        content_type=file.content_type or "image/jpeg",
    )
    return JobCreateResponse(job_id=job.job_id, status=job.status, created_at=job.created_at)
