"""MVP job store implementation — process-local, in-memory."""
import threading
from datetime import datetime, timezone
from typing import Dict, List, Optional

from .models import JobRecord, JobStatus, utcnow
from .store import JobRepository


class InMemoryJobRepository(JobRepository):
    """Thread-safe in-memory implementation.

    Tradeoff (explicit): state is lost on process restart and cannot be
    shared across multiple OS processes or machines. Acceptable for
    Phase 1/2 (single process, colocated worker threads). NOT acceptable
    once the worker pool needs to run as separate processes/machines —
    that's exactly the trigger for migrating to a Postgres-backed
    implementation of this same interface.
    """

    def __init__(self):
        self._store: Dict[str, JobRecord] = {}
        self._lock = threading.Lock()

    def create(self, job: JobRecord) -> None:
        with self._lock:
            self._store[job.job_id] = job

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            return self._store.get(job_id)

    def update(self, job_id: str, **fields) -> Optional[JobRecord]:
        with self._lock:
            job = self._store.get(job_id)
            if job is None:
                return None
            for key, value in fields.items():
                setattr(job, key, value)
            job.updated_at = utcnow()
            return job

    def list_stale(self, status: JobStatus, older_than_seconds: float) -> List[JobRecord]:
        now = datetime.now(timezone.utc)
        with self._lock:
            return [
                job
                for job in self._store.values()
                if job.status == status
                and (now - job.updated_at).total_seconds() > older_than_seconds
            ]
