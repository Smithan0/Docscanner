"""
API-process composition root.

Deliberately engine-free: this module (and everything else under
apps/api except main.py's narrow, documented exception — see
apps/api/main.py) must never import packages.engine, directly or
transitively. That's what keeps the apps/api Docker image free of
OpenCV/Tesseract (Phase 7 exit criterion).

Backend selection itself lives in packages/config/backends.py, shared
with apps/worker/container.py, so the two composition roots don't
duplicate that logic — this module only adds what's api-specific
(JobService).
"""
from functools import lru_cache

from packages.config.backends import get_job_repository, get_queue, get_storage
from packages.config.settings import settings

from .services.job_service import JobService

__all__ = ["get_job_repository", "get_queue", "get_storage", "get_job_service"]


@lru_cache
def get_job_service() -> JobService:
    return JobService(
        repo=get_job_repository(),
        queue=get_queue(),
        storage=get_storage(),
        storage_backend_name=settings.storage_backend,
    )
