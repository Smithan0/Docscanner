"""
Pydantic response models for the /api/v1/jobs endpoints.

Reconstructed for the apps/+packages/ restructuring: the original
export referenced `app.schemas.job.{JobCreateResponse,
JobStatusResponse, JobResultResponse}` from both routers, but the file
itself wasn't present in what was provided. Field names and types below
are read directly off how each router constructs its response object
(see apps/api/routers/uploads.py and jobs.py) — not invented
independently.
"""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from packages.jobs.models import JobStatus


class JobCreateResponse(BaseModel):
    job_id: str
    status: JobStatus
    created_at: datetime


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobStatus
    progress_stage: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int
    created_at: datetime
    updated_at: datetime


class JobResultResponse(BaseModel):
    job_id: str
    status: JobStatus
    extracted_text: Optional[str] = None
    ocr_confidence: Optional[float] = None
    # MVP: a raw storage key. A production deployment should return a
    # signed, time-limited URL here instead once the active
    # StorageBackend exposes one — out of scope for this restructuring
    # pass, flagged in the accompanying summary.
    result_url: Optional[str] = None
