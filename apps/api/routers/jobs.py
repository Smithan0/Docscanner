"""
GET /api/v1/jobs/{job_id} and GET /api/v1/jobs/{job_id}/result —
read-only, stateless lookups against the job metadata store. Neither
route touches the queue or the processing engine; both only ever read
through JobService.
"""
from fastapi import APIRouter, Depends, HTTPException

from packages.jobs.models import JobStatus

from ..dependencies import get_service, get_tenant_id
from ..schemas.job import JobResultResponse, JobStatusResponse
from ..services.job_service import JobService

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobStatusResponse)
def get_job_status(
    job_id: str,
    tenant_id: str = Depends(get_tenant_id),
    service: JobService = Depends(get_service),
) -> JobStatusResponse:
    job = service.get_job(job_id, tenant_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return JobStatusResponse(
        job_id=job.job_id,
        status=job.status,
        progress_stage=job.progress_stage,
        error_message=job.error_message,
        retry_count=job.retry_count,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("/{job_id}/result", response_model=JobResultResponse)
def get_job_result(
    job_id: str,
    tenant_id: str = Depends(get_tenant_id),
    service: JobService = Depends(get_service),
) -> JobResultResponse:
    job = service.get_job(job_id, tenant_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != JobStatus.COMPLETED:
        raise HTTPException(
            status_code=409,
            detail=f"Job is not completed yet (current status: {job.status.value}).",
        )
    return JobResultResponse(
        job_id=job.job_id,
        status=job.status,
        extracted_text=job.output_text,
        ocr_confidence=job.ocr_confidence,
        result_url=job.output_pdf_ref,
    )
