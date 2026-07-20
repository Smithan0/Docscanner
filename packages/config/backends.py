"""
Shared backend-selection factory.

Both `apps/api/container.py` and `apps/worker/container.py` call into
this module to build QueueBackend/StorageBackend/JobRepository instances
from `settings` — this is what eliminates duplicated backend-selection
logic between the two composition roots.

Deliberately engine-free: this module must never import `packages.engine`.
That's what lets `apps/api/container.py` (which imports only this module)
avoid pulling OpenCV/Tesseract into the API process's import graph.
Only `apps/worker/container.py` additionally builds the engine.

Every factory is `@lru_cache`-wrapped so the API and worker share the
exact same singleton instances when colocated in one process (the
Phase 1/2 MVP topology) — this matters specifically for the in-memory
backends, which are process-local and useless if two separate instances
are constructed.
"""
from functools import lru_cache

from packages.jobs.memory_store import InMemoryJobRepository
from packages.jobs.store import JobRepository
from packages.queue.backend import QueueBackend
from packages.queue.memory_queue import InMemoryQueue
from packages.storage.backend import StorageBackend
from packages.storage.filesystem_store import FilesystemStorage

from .settings import settings


@lru_cache
def get_storage() -> StorageBackend:
    if settings.storage_backend == "filesystem":
        return FilesystemStorage(settings.storage_root)
    if settings.storage_backend == "s3":
        from packages.storage.s3_store import S3CompatibleStorage  # local import: optional dependency

        return S3CompatibleStorage(
            bucket=settings.s3_bucket,
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url or None,
            access_key=settings.s3_access_key or None,
            secret_key=settings.s3_secret_key or None,
        )
    raise ValueError(f"Unsupported storage backend: {settings.storage_backend}")


@lru_cache
def get_queue() -> QueueBackend:
    if settings.queue_backend == "memory":
        return InMemoryQueue()
    if settings.queue_backend == "redis":
        from packages.queue.redis_queue import RedisQueue  # local import: optional dependency

        return RedisQueue(settings.redis_url)
    raise ValueError(f"Unsupported queue backend: {settings.queue_backend}")


@lru_cache
def get_job_repository() -> JobRepository:
    return InMemoryJobRepository()
