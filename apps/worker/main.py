"""
Standalone worker process entrypoint: `python -m apps.worker.main`.

Only meaningful when settings.worker_mode == "standalone" — i.e. once
queue_backend and storage_backend are both non-memory (typically Redis
+ filesystem or Redis + S3), so this process and a separately-running
`uvicorn apps.api.main:app` genuinely share state through the backend
rather than through process memory.

Running this alongside the API with the default in-memory backends
does NOT work — each process would get its own separate InMemoryQueue/
InMemoryJobRepository, and jobs enqueued by the API would never be seen
here. See packages/config/settings.py's `worker_mode` docstring.
"""
import logging
import signal
import sys
import threading

from packages.config.settings import settings
from packages.observability.logging import configure_logging

from .container import get_engine
from .processor import WorkerPool
from .sweeper import StaleJobSweeper

configure_logging()
logger = logging.getLogger("docscanner.worker.main")


def main() -> None:
    if settings.worker_mode != "standalone" and settings.queue_backend == "memory":
        logger.warning(
            "worker_mode=%s with queue_backend=memory — this standalone worker process "
            "cannot see jobs enqueued by a separate API process. Set "
            "DOCSCANNER_QUEUE_BACKEND=redis (and a shared storage backend) for genuine "
            "process separation, or run the API alone with worker_mode=colocated instead.",
            settings.worker_mode,
        )

    from .container import get_job_repository, get_queue, get_storage

    pool = WorkerPool(
        size=settings.worker_pool_size,
        queue=get_queue(),
        repo=get_job_repository(),
        storage=get_storage(),
        engine=get_engine(),
        dequeue_timeout=settings.worker_dequeue_timeout_seconds,
    )
    sweeper = StaleJobSweeper(
        repo=get_job_repository(),
        queue=get_queue(),
        stale_threshold_seconds=settings.stale_job_threshold_seconds,
        sweep_interval_seconds=settings.stale_job_sweep_interval_seconds,
    )

    stop_event = threading.Event()

    def _handle_shutdown(signum, frame):  # noqa: ARG001
        logger.info("received shutdown signal, stopping worker pool + sweeper")
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    pool.start()
    sweeper_thread = threading.Thread(target=sweeper.run_forever, daemon=True)
    sweeper_thread.start()
    logger.info(
        "standalone worker started: pool_size=%d queue_backend=%s storage_backend=%s",
        settings.worker_pool_size, settings.queue_backend, settings.storage_backend,
    )

    stop_event.wait()
    pool.stop()
    sweeper.stop()
    logger.info("standalone worker stopped cleanly")


if __name__ == "__main__":
    sys.exit(main())
