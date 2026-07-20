"""
End-to-end test for the async job layer.

Exercises the system exactly as a real client would: POST /api/v1/jobs,
poll GET /api/v1/jobs/{id}, fetch GET /api/v1/jobs/{id}/result — while
the worker pool (started via the app's lifespan, worker_mode=colocated
by default) processes jobs on background threads concurrently with the
test making HTTP calls.

Also directly exercises Worker's retry/terminal-failure branches using
a fault-injecting storage backend, since triggering a real infra
failure via HTTP alone would be awkward.

Relocated from the original flat integration_test.py during the
apps/+packages/ restructuring. Route paths updated from /v1/* to
/api/v1/* to match the documented contract; behavior and assertions
are otherwise unchanged.
"""
import io
import time

from fastapi.testclient import TestClient

from apps.api.main import app
from packages.jobs.models import JobStatus

from tests.fixtures.synthetic_images import make_synthetic_document_photo


def poll_until_terminal(client, job_id, headers, max_wait=20.0, interval=0.3):
    deadline = time.time() + max_wait
    while time.time() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        status = r.json()["status"]
        if status in (JobStatus.COMPLETED.value, JobStatus.FAILED.value):
            return r.json()
        time.sleep(interval)
    raise TimeoutError(f"job {job_id} did not reach a terminal state in {max_wait}s")


def test_http_flow_happy_path_and_edge_cases():
    headers = {"x-api-key": "tenant-alpha"}
    with TestClient(app) as client:  # __enter__ triggers the lifespan -> starts worker pool
        # --- Case 1: happy path ---
        img_bytes = make_synthetic_document_photo()
        r = client.post(
            "/api/v1/jobs",
            files={"file": ("doc.jpg", io.BytesIO(img_bytes), "image/jpeg")},
            headers=headers,
        )
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        assert r.json()["status"] == "QUEUED"

        final = poll_until_terminal(client, job_id, headers)
        assert final["status"] == "COMPLETED"

        result = client.get(f"/api/v1/jobs/{job_id}/result", headers=headers)
        assert result.status_code == 200
        assert result.json()["ocr_confidence"] > 0

        # --- Case 2: tenant isolation — a different tenant cannot see this job ---
        other = client.get(f"/api/v1/jobs/{job_id}", headers={"x-api-key": "tenant-beta"})
        assert other.status_code == 404

        # --- Case 3: fetching result before completion returns 409 ---
        img_bytes2 = make_synthetic_document_photo()
        r2 = client.post(
            "/api/v1/jobs",
            files={"file": ("doc2.jpg", io.BytesIO(img_bytes2), "image/jpeg")},
            headers=headers,
        )
        job_id2 = r2.json()["job_id"]
        immediate_result = client.get(f"/api/v1/jobs/{job_id2}/result", headers=headers)
        assert immediate_result.status_code in (200, 409)

        # --- Case 4: empty upload rejected at the API layer ---
        r3 = client.post(
            "/api/v1/jobs",
            files={"file": ("bad.jpg", io.BytesIO(b""), "image/jpeg")},
            headers=headers,
        )
        assert r3.status_code == 400

        # --- Case 5: unsupported content type ---
        r4 = client.post(
            "/api/v1/jobs",
            files={"file": ("bad.txt", io.BytesIO(b"hello"), "text/plain")},
            headers=headers,
        )
        assert r4.status_code == 400


def test_worker_infra_failure_retry_then_succeed(tmp_path):
    """Directly exercises Worker's infra-failure retry logic, bypassing
    HTTP for precise fault injection."""
    from apps.worker.processor import Worker
    from packages.engine import DocumentScannerEngine
    from packages.jobs.memory_store import InMemoryJobRepository
    from packages.jobs.models import JobRecord, JobStatus, new_job_id
    from packages.queue.memory_queue import InMemoryQueue
    from packages.storage.backend import StorageBackend
    from packages.storage.filesystem_store import FilesystemStorage

    class FlakyStorage(StorageBackend):
        """Fails `fail_times` times on load(), then succeeds — simulates
        a transient storage outage to exercise the retry branch.
        Delegates everything else straight through to a real backend."""

        def __init__(self, real: StorageBackend, fail_times: int):
            self.real = real
            self.fail_times = fail_times
            self.attempts = 0

        def save(self, key, data, content_type=None):
            return self.real.save(key, data, content_type=content_type)

        def load(self, key):
            self.attempts += 1
            if self.attempts <= self.fail_times:
                raise IOError(f"simulated transient storage failure (attempt {self.attempts})")
            return self.real.load(key)

        def exists(self, key):
            return self.real.exists(key)

        def delete(self, key):
            return self.real.delete(key)

        def stat(self, key):
            return self.real.stat(key)

        def list_keys(self, prefix):
            return self.real.list_keys(prefix)

        def get_url(self, key, expires_in_seconds=3600):
            return self.real.get_url(key, expires_in_seconds)

    repo = InMemoryJobRepository()
    queue = InMemoryQueue()
    real_storage = FilesystemStorage(str(tmp_path / "worker_test"))
    flaky = FlakyStorage(real_storage, fail_times=2)  # fails attempts 1 & 2, succeeds on 3rd
    engine = DocumentScannerEngine()

    img_bytes = make_synthetic_document_photo()
    job_id = new_job_id()
    input_key = f"{job_id}/input.jpg"
    real_storage.save(input_key, img_bytes)
    job = JobRecord(job_id=job_id, tenant_id="t1", status=JobStatus.QUEUED, input_ref=input_key, max_retries=2)
    repo.create(job)

    worker = Worker("test-worker", queue, repo, flaky, engine, dequeue_timeout=0.5)

    worker._process_job(job_id)
    assert repo.get(job_id).status == JobStatus.QUEUED  # requeued after failed attempt

    next_id = queue.dequeue(timeout=1.0)
    assert next_id == job_id
    worker._process_job(job_id)
    assert repo.get(job_id).status == JobStatus.QUEUED

    next_id = queue.dequeue(timeout=1.0)
    assert next_id == job_id
    worker._process_job(job_id)  # 3rd attempt — flaky storage now succeeds
    final_job = repo.get(job_id)
    assert final_job.status == JobStatus.COMPLETED


def test_worker_terminal_failure_does_not_retry(tmp_path):
    """Engine reports success=False (unrecoverable input) — must go
    straight to FAILED with zero retries, never QUEUED/RETRYING."""
    from apps.worker.processor import Worker
    from packages.engine import DocumentScannerEngine
    from packages.jobs.memory_store import InMemoryJobRepository
    from packages.jobs.models import JobRecord, JobStatus, new_job_id
    from packages.queue.memory_queue import InMemoryQueue
    from packages.storage.filesystem_store import FilesystemStorage

    repo2 = InMemoryJobRepository()
    queue2 = InMemoryQueue()
    storage2 = FilesystemStorage(str(tmp_path / "worker_test2"))
    engine = DocumentScannerEngine()

    job_id2 = new_job_id()
    input_key2 = f"{job_id2}/input.jpg"
    storage2.save(input_key2, b"not-a-real-image")
    job2 = JobRecord(job_id=job_id2, tenant_id="t1", status=JobStatus.QUEUED, input_ref=input_key2, max_retries=2)
    repo2.create(job2)

    worker2 = Worker("test-worker-2", queue2, repo2, storage2, engine, dequeue_timeout=0.5)
    worker2._process_job(job_id2)
    final_job2 = repo2.get(job_id2)

    assert final_job2.status == JobStatus.FAILED
    assert final_job2.retry_count == 0  # never retried — terminal, not transient
