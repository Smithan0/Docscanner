"""
Tests for InMemoryJobRepository, including list_stale() — added during
the apps/+packages/ restructuring to replace apps/worker/sweeper.py's
prior direct reach into the repository's private _lock/_store
attributes (see the discovery audit, finding §6).
"""
import time

from packages.jobs.memory_store import InMemoryJobRepository
from packages.jobs.models import JobRecord, JobStatus, new_job_id


def _make_job(status: JobStatus) -> JobRecord:
    return JobRecord(job_id=new_job_id(), tenant_id="t1", status=status, input_ref="t1/x/input.jpg")


def test_create_get_update_round_trip():
    repo = InMemoryJobRepository()
    job = _make_job(JobStatus.QUEUED)
    repo.create(job)

    fetched = repo.get(job.job_id)
    assert fetched is not None
    assert fetched.status == JobStatus.QUEUED

    updated = repo.update(job.job_id, status=JobStatus.PROCESSING, progress_stage="loading_input")
    assert updated.status == JobStatus.PROCESSING
    assert updated.progress_stage == "loading_input"


def test_update_missing_job_returns_none():
    repo = InMemoryJobRepository()
    assert repo.update("does-not-exist", status=JobStatus.FAILED) is None


def test_list_stale_only_returns_jobs_past_the_threshold():
    repo = InMemoryJobRepository()

    fresh = _make_job(JobStatus.PROCESSING)
    repo.create(fresh)

    stale = _make_job(JobStatus.PROCESSING)
    repo.create(stale)
    # Force this one's updated_at into the past without waiting in real time.
    stale.updated_at = stale.updated_at.replace(year=stale.updated_at.year - 1)

    wrong_status = _make_job(JobStatus.COMPLETED)
    repo.create(wrong_status)

    results = repo.list_stale(JobStatus.PROCESSING, older_than_seconds=60.0)
    result_ids = {j.job_id for j in results}

    assert stale.job_id in result_ids
    assert fresh.job_id not in result_ids
    assert wrong_status.job_id not in result_ids
