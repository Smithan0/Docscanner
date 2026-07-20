"""
StaleJobSweeper tests — verifies the sweep-and-requeue and
sweep-and-fail-permanently paths, now driven entirely through the
public JobRepository interface (list_stale/get/update), with no
knowledge of which concrete repository implementation is behind it.
"""
from apps.worker.sweeper import StaleJobSweeper
from packages.jobs.memory_store import InMemoryJobRepository
from packages.jobs.models import JobRecord, JobStatus, new_job_id
from packages.queue.memory_queue import InMemoryQueue


def test_sweep_requeues_stale_job_under_max_retries():
    repo = InMemoryJobRepository()
    queue = InMemoryQueue()

    job = JobRecord(
        job_id=new_job_id(), tenant_id="t1", status=JobStatus.PROCESSING,
        input_ref="t1/x/input.jpg", retry_count=0, max_retries=2,
    )
    repo.create(job)
    job.updated_at = job.updated_at.replace(year=job.updated_at.year - 1)  # force "stale"

    sweeper = StaleJobSweeper(repo=repo, queue=queue, stale_threshold_seconds=1.0)
    sweeper._sweep_once()

    swept = repo.get(job.job_id)
    assert swept.status == JobStatus.QUEUED
    assert swept.retry_count == 1
    assert queue.dequeue(timeout=0.1) == job.job_id


def test_sweep_fails_permanently_once_max_retries_exhausted():
    repo = InMemoryJobRepository()
    queue = InMemoryQueue()

    job = JobRecord(
        job_id=new_job_id(), tenant_id="t1", status=JobStatus.PROCESSING,
        input_ref="t1/x/input.jpg", retry_count=2, max_retries=2,
    )
    repo.create(job)
    job.updated_at = job.updated_at.replace(year=job.updated_at.year - 1)

    sweeper = StaleJobSweeper(repo=repo, queue=queue, stale_threshold_seconds=1.0)
    sweeper._sweep_once()

    swept = repo.get(job.job_id)
    assert swept.status == JobStatus.FAILED
    assert queue.dequeue(timeout=0.1) is None
