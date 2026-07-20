"""
FastAPI application entrypoint.

Two worker topologies, controlled by settings.worker_mode:

- "colocated" (default): the worker pool and stale-job sweeper start as
  background threads inside this process's lifespan. Required when
  queue_backend or storage_backend is "memory" (Phase 1/2 MVP) — those
  backends are process-local, so a separate apps/worker process would
  never observe jobs this process enqueues.
- "standalone": this process does NOT start a worker pool. Run
  `python -m apps.worker.main` as an independent process instead — only
  meaningful once queue_backend/storage_backend are non-memory (e.g.
  DOCSCANNER_QUEUE_BACKEND=redis).

Boundary note: the "colocated" branch below imports apps.worker (and
therefore, transitively, packages.engine) — but only inside the
lifespan function body, and only when worker_mode is actually
"colocated". A plain `import apps.api.main` never touches
apps.worker/packages.engine/cv2/pytesseract; that only happens if the
app is actually started in colocated mode. In "standalone" mode this
branch never executes, and a Phase 7 API-only Docker image simply
wouldn't ship apps/worker or packages/engine at all — the real
guarantee comes from what's packaged into that image, not from this
file's text. Every router, schema, and service under apps/api has zero
reference to packages.engine, unconditionally.
"""
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI

from packages.config.settings import settings
from packages.observability.logging import configure_logging

from .container import get_job_repository, get_queue, get_storage
from .routers import jobs, uploads

configure_logging()
logger = logging.getLogger("docscanner.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.worker_mode == "colocated":
        from apps.worker.container import get_engine
        from apps.worker.processor import WorkerPool
        from apps.worker.sweeper import StaleJobSweeper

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
        pool.start()
        sweeper_thread = threading.Thread(target=sweeper.run_forever, daemon=True)
        sweeper_thread.start()

        app.state.worker_pool = pool
        app.state.sweeper = sweeper
        logger.info("worker pool + sweeper started in-process (worker_mode=colocated)")
    else:
        app.state.worker_pool = None
        app.state.sweeper = None
        logger.info(
            "worker_mode=standalone — this process will NOT process jobs. "
            "Run `python -m apps.worker.main` separately."
        )

    yield

    if app.state.worker_pool is not None:
        app.state.worker_pool.stop()
    if app.state.sweeper is not None:
        app.state.sweeper.stop()


app = FastAPI(title="DocScanner API", version="1.0", lifespan=lifespan)
app.include_router(uploads.router)
app.include_router(jobs.router)


@app.get("/health")
def health():
    return {"status": "ok"}
