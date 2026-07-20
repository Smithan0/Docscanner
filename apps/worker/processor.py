"""
Worker — the consumer half of the job system.

A Worker is a plain loop: dequeue a job_id, load its input, run it through
DocumentScannerEngine, persist the output, update the job record. It knows
nothing about HTTP, and nothing about which queue/storage/repository
backend is in use — it only depends on the abstract interfaces, exactly
like JobService does. This is what lets the *same* Worker class run as a
thread inside the API process (MVP), as a separate OS process on the same
machine (Phase 2), or as a Celery task body on a fleet of machines
(Phase 3) with zero code changes.

Failure handling is the important design decision here — see
`_handle_infra_failure` vs the terminal-failure branch in `_process_job`
for the retryable/terminal distinction.
"""
import logging
import threading
import time
from typing import Optional

from packages.jobs.models import JobStatus
from packages.jobs.store import JobRepository
from packages.queue.backend import QueueBackend
from packages.storage.backend import StorageBackend

from packages.engine import DocumentScannerEngine

logger = logging.getLogger("docscanner.worker")


class Worker:
    """A single worker loop. Stateless beyond the shutdown flag it checks
    between dequeues — all job state lives in the repository."""

    def __init__(
        self,
        worker_id: str,
        queue: QueueBackend,
        repo: JobRepository,
        storage: StorageBackend,
        engine: DocumentScannerEngine,
        dequeue_timeout: float = 1.0,
    ):
        self.worker_id = worker_id
        self.queue = queue
        self.repo = repo
        self.storage = storage
        self.engine = engine
        self.dequeue_timeout = dequeue_timeout
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run_forever(self) -> None:
        logger.info("worker %s started", self.worker_id)
        while not self._stop_event.is_set():
            # Short blocking timeout, not an infinite block — this is what
            # lets the worker notice `stop()` promptly instead of only on
            # the next job arrival, which matters for graceful shutdown.
            job_id = self.queue.dequeue(timeout=self.dequeue_timeout)
            if job_id is None:
                continue
            self._process_job(job_id)
        logger.info("worker %s stopped", self.worker_id)

    def _process_job(self, job_id: str) -> None:
        job = self.repo.get(job_id)
        if job is None:
            # Should not happen in the in-memory MVP (repo and queue share
            # a process), but a distributed queue can outlive its metadata
            # store's record of a job — never assume the two are in sync.
            logger.warning("job %s dequeued but has no repository record; dropping", job_id)
            return

        self.repo.update(job_id, status=JobStatus.PROCESSING, progress_stage="loading_input")

        try:
            image_bytes = self.storage.load(job.input_ref)
        except Exception as e:  # noqa: BLE001 - any storage I/O error is infra-level, retryable
            self._handle_infra_failure(job_id, f"Failed to load input from storage: {e}")
            return

        self.repo.update(job_id, progress_stage="running_pipeline")
        try:
            result = self.engine.process(image_bytes)
        except Exception as e:  # noqa: BLE001 - defensive: engine contract says it never raises,
            # but a worker must never trust that blindly. Treated as infra-level since it
            # indicates a bug/crash, not a judgment the engine made about the input.
            self._handle_infra_failure(job_id, f"Unexpected engine crash: {e}")
            return

        if not result.success:
            # The engine already distinguished this input as unrecoverable
            # (corrupt file, oversized, or a hard-fail config toggle).
            # Retrying will not change that outcome, so this is TERMINAL —
            # no retry_count increment, no requeue.
            self.repo.update(
                job_id,
                status=JobStatus.FAILED,
                progress_stage=None,
                error_message="; ".join(result.errors) or "Processing failed for an unspecified reason.",
            )
            logger.info("job %s terminally failed (bad input): %s", job_id, result.errors)
            return

        try:
            output_pdf_key: Optional[str] = None
            output_pdf_size: Optional[int] = None
            output_text_key: Optional[str] = None
            # Tenant-scoped key namespace, matching input_ref's convention —
            # keeps every artifact for a job discoverable under one prefix.
            prefix = f"{job.tenant_id}/{job_id}"

            if result.pdf_bytes:
                output_pdf_key = f"{prefix}/output.pdf"
                self.storage.save(output_pdf_key, result.pdf_bytes, content_type="application/pdf")
                output_pdf_size = len(result.pdf_bytes)

            if result.extracted_text:
                output_text_key = f"{prefix}/text.txt"
                self.storage.save(
                    output_text_key, result.extracted_text.encode("utf-8"), content_type="text/plain"
                )
        except Exception as e:  # noqa: BLE001 - storage I/O failure, infra-level, retryable
            self._handle_infra_failure(job_id, f"Failed to persist output: {e}")
            return

        # Full text lives as a blob (output_text_ref); only a short preview is
        # cached inline on the job record so status/list views stay cheap even
        # for long documents. `output_text` (full inline copy) is kept too for
        # MVP simplicity — see storage-layer design notes on when to drop it.
        preview = (result.extracted_text or "")[:500]

        self.repo.update(
            job_id,
            status=JobStatus.COMPLETED,
            progress_stage="done",
            error_message=None,
            output_pdf_ref=output_pdf_key,
            output_pdf_size_bytes=output_pdf_size,
            output_text_ref=output_text_key,
            output_text_preview=preview,
            output_text=result.extracted_text,
            ocr_confidence=result.ocr_confidence,
        )
        logger.info(
            "job %s completed (ocr_confidence=%.1f, warnings=%s)",
            job_id, result.ocr_confidence, result.warnings,
        )

    def _handle_infra_failure(self, job_id: str, message: str) -> None:
        """Infrastructure-level failure — storage flaked, the process hit
        an unexpected exception, etc. Unlike a terminal engine failure,
        this kind of failure is plausibly transient, so it gets a bounded
        number of retries before being given up on."""
        job = self.repo.get(job_id)
        if job is None:
            logger.warning("job %s vanished during infra-failure handling", job_id)
            return

        if job.retry_count < job.max_retries:
            new_count = job.retry_count + 1
            self.repo.update(
                job_id,
                status=JobStatus.RETRYING,
                retry_count=new_count,
                error_message=message,
                progress_stage=None,
            )
            logger.warning(
                "job %s failed (attempt %d/%d), requeueing: %s",
                job_id, new_count, job.max_retries, message,
            )
            # Re-queue immediately for the MVP in-memory queue. A production
            # Redis/Celery backend would typically apply a backoff delay
            # here (e.g. via a delayed-task mechanism) rather than an
            # instant requeue, to avoid hammering a struggling dependency.
            self.repo.update(job_id, status=JobStatus.QUEUED)
            self.queue.enqueue(job_id)
        else:
            self.repo.update(
                job_id,
                status=JobStatus.FAILED,
                error_message=f"Max retries ({job.max_retries}) exceeded. Last error: {message}",
                progress_stage=None,
            )
            logger.error("job %s permanently failed after %d retries: %s", job_id, job.max_retries, message)


class WorkerPool:
    """Manages N Worker instances, each on its own thread.

    Thread-based concurrency is an explicit MVP choice: OpenCV and
    Tesseract both release the GIL during their C-level calls, so threads
    give real parallelism for this specific workload without the
    complexity of multiprocessing. The moment workers need to run on
    separate machines (Phase 3), this class is replaced by N independent
    Celery worker processes — the `Worker._process_job` logic itself does
    not change, only how many OS-level processes are running it.
    """

    def __init__(
        self,
        size: int,
        queue: QueueBackend,
        repo: JobRepository,
        storage: StorageBackend,
        engine: DocumentScannerEngine,
        dequeue_timeout: float = 1.0,
    ):
        self.workers = [
            Worker(
                worker_id=f"worker-{i}",
                queue=queue,
                repo=repo,
                storage=storage,
                engine=engine,
                dequeue_timeout=dequeue_timeout,
            )
            for i in range(size)
        ]
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for worker in self.workers:
            t = threading.Thread(target=worker.run_forever, name=worker.worker_id, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, join_timeout: float = 5.0) -> None:
        for worker in self.workers:
            worker.stop()
        for t in self._threads:
            t.join(timeout=join_timeout)
