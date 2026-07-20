"""
JobService orchestrates job creation and lookup.

This is the only layer allowed to coordinate across JobRepository +
StorageBackend + QueueBackend. Routers stay dumb (HTTP concerns only);
the worker pool stays dumb (pipeline execution only) — all
cross-cutting "what happens when a job is created" logic has exactly
one home.
"""
import hashlib
import logging
from typing import Optional

from packages.jobs.models import JobRecord, JobStatus, new_job_id
from packages.jobs.store import JobRepository
from packages.queue.backend import QueueBackend
from packages.security.sanitization import strip_exif
from packages.storage.backend import StorageBackend

logger = logging.getLogger("docscanner.job_service")


class JobService:
    def __init__(
        self,
        repo: JobRepository,
        queue: QueueBackend,
        storage: StorageBackend,
        storage_backend_name: str = "filesystem",
    ):
        self.repo = repo
        self.queue = queue
        self.storage = storage
        self.storage_backend_name = storage_backend_name

    def create_job(self, tenant_id: str, image_bytes: bytes, content_type: str = "image/jpeg") -> JobRecord:
        """Persists the (already validated, by packages.security.validation)
        upload and enqueues a job. Returns immediately — never invokes the
        processing engine directly."""
        job_id = new_job_id()

        # EXIF stripping happens here: after validation.py has already
        # accepted the upload, before anything is persisted. The stored
        # artifact and everything downstream (engine, PDF export) never
        # sees the original metadata. Best-effort — falls back to the
        # unmodified bytes if stripping fails for a format Pillow can't
        # round-trip cleanly, rather than blocking the job outright.
        try:
            image_bytes = strip_exif(image_bytes)
        except Exception as e:  # noqa: BLE001 - sanitization is best-effort, not a hard gate
            logger.warning("EXIF stripping failed for a new upload, continuing with original bytes: %s", e)

        input_key = f"{tenant_id}/{job_id}/input.jpg"
        self.storage.save(input_key, image_bytes, content_type=content_type)

        job = JobRecord(
            job_id=job_id,
            tenant_id=tenant_id,
            status=JobStatus.QUEUED,
            input_ref=input_key,
            input_content_type=content_type,
            input_size_bytes=len(image_bytes),
            input_checksum_sha256=hashlib.sha256(image_bytes).hexdigest(),
            storage_backend=self.storage_backend_name,
        )
        self.repo.create(job)
        self.queue.enqueue(job_id)
        return job

    def get_job(self, job_id: str, tenant_id: str) -> Optional[JobRecord]:
        """Ownership-scoped lookup — a job belonging to another tenant is
        reported as not found, not as a permission error, to avoid
        leaking job_id existence across tenants."""
        job = self.repo.get(job_id)
        if job is None or job.tenant_id != tenant_id:
            return None
        return job
