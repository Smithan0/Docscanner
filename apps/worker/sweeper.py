"""
Stale-job sweeper — closes the one gap Worker's own retry logic cannot
cover: a worker process that dies *silently* mid-job (killed, OOM, host
crash) leaves a job stuck in PROCESSING forever, since nothing ever calls
`_handle_infra_failure` for it.

The sweeper periodically scans for jobs stuck in PROCESSING past a
threshold and requeues them as RETRYING, subject to the same
`max_retries` cap as any other infra-level failure. This is a standard
pattern in distributed job systems (SQS visibility timeouts and Celery's
task time limits solve the same problem at the queue layer; this sweeper
solves it at the repository layer instead, which is the correct division
of responsibility for a repository — like InMemoryJobRepository — that
doesn't have a native equivalent).

Uses `JobRepository.list_stale()`, added to the abstract interface
during the apps/+packages/ restructuring specifically to remove this
class's prior dependency on InMemoryJobRepository's private `_lock`/
`_store` attributes. That direct reach-through would have broken the
moment a Postgres-backed JobRepository (Phase 3) existed; a proper
interface method lets each backend implement the stale-scan however
suits it (a full scan in memory, an indexed query in Postgres).
"""
import logging
import threading
import time

from packages.jobs.models import JobStatus
from packages.jobs.store import JobRepository
from packages.queue.backend import QueueBackend

logger = logging.getLogger("docscanner.worker.sweeper")


class StaleJobSweeper:
    def __init__(
        self,
        repo: JobRepository,
        queue: QueueBackend,
        stale_threshold_seconds: float = 120.0,
        sweep_interval_seconds: float = 30.0,
    ):
        self.repo = repo
        self.queue = queue
        self.stale_threshold_seconds = stale_threshold_seconds
        self.sweep_interval_seconds = sweep_interval_seconds
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run_forever(self) -> None:
        logger.info("stale-job sweeper started (threshold=%.0fs)", self.stale_threshold_seconds)
        while not self._stop_event.wait(self.sweep_interval_seconds):
            self._sweep_once()

    def _sweep_once(self) -> None:
        stale_jobs = self.repo.list_stale(JobStatus.PROCESSING, self.stale_threshold_seconds)
        stale_job_ids = [job.job_id for job in stale_jobs]

        for job_id in stale_job_ids:
            job = self.repo.get(job_id)
            if job is None or job.status != JobStatus.PROCESSING:
                continue  # finished or changed state between the scan and now
            if job.retry_count < job.max_retries:
                new_count = job.retry_count + 1
                self.repo.update(
                    job_id,
                    status=JobStatus.QUEUED,
                    retry_count=new_count,
                    error_message=f"Recovered from a stale PROCESSING state (attempt {new_count}).",
                )
                self.queue.enqueue(job_id)
                logger.warning("swept stale job %s back to QUEUED (attempt %d)", job_id, new_count)
            else:
                self.repo.update(
                    job_id,
                    status=JobStatus.FAILED,
                    error_message="Stale PROCESSING state exceeded max retries — worker likely crashed repeatedly.",
                )
                logger.error("job %s permanently failed after repeated stale-processing recovery attempts", job_id)
