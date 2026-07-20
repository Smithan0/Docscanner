"""
Worker-process composition root.

The only composition root allowed to build packages.engine instances.
Mirrors apps/api/container.py's backend wiring via the shared
packages/config/backends factory (so the API and worker share the same
singleton QueueBackend/StorageBackend/JobRepository instances when
colocated in one process), and additionally provides get_engine().
"""
from functools import lru_cache

from packages.config.backends import get_job_repository, get_queue, get_storage
from packages.engine import DocumentScannerEngine, PipelineConfig

__all__ = ["get_job_repository", "get_queue", "get_storage", "get_engine"]


@lru_cache
def get_engine() -> DocumentScannerEngine:
    return DocumentScannerEngine(PipelineConfig())
