"""Job domain model — the single source of truth for job state.

The API layer and worker layer are both stateless; all coordination between
them happens through JobRecord objects living in a JobRepository. Neither
layer holds any per-job state in memory beyond what it reads from the
repository on each access.
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


def new_job_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class JobRecord:
    job_id: str
    tenant_id: str
    status: JobStatus
    input_ref: str                              # storage key for the raw upload

    # -- Storage-layer tracking (Phase 4) --
    # Every *_ref field is an opaque storage key, never a path or URL —
    # that's what keeps this schema unchanged across a filesystem->S3 migration.
    input_content_type: Optional[str] = None
    input_size_bytes: Optional[int] = None
    input_checksum_sha256: Optional[str] = None     # integrity check + cheap dedup signal
    processed_image_ref: Optional[str] = None        # corrected/warped image, optional artifact
    output_pdf_ref: Optional[str] = None             # storage key for the generated PDF
    output_pdf_size_bytes: Optional[int] = None
    output_text_ref: Optional[str] = None            # storage key for the full OCR text blob
    output_text_preview: Optional[str] = None        # first ~500 chars, cached inline for quick display
    storage_backend: Optional[str] = None            # "filesystem" | "s3" — which backend wrote this job's artifacts
    expires_at: Optional[datetime] = None            # retention/lifecycle cutoff, enforced by a sweeper or bucket lifecycle rule

    # -- Processing state (Phase 3) --
    output_text: Optional[str] = None            # extracted OCR text (MVP: full text stored inline)
    ocr_confidence: Optional[float] = None
    progress_stage: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 2
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
