"""
Abstract job queue.

The worker pool depends only on this interface, never on a concrete
backend. Swapping InMemoryQueue for a Redis/Celery/SQS-backed queue in
Phase 3 is a composition-root config change (see app/core/container.py),
not a rewrite of any worker or API code.
"""
from abc import ABC, abstractmethod
from typing import Optional


class QueueBackend(ABC):
    @abstractmethod
    def enqueue(self, job_id: str) -> None:
        """Push a job_id onto the queue for a worker to pick up."""

    @abstractmethod
    def dequeue(self, timeout: Optional[float] = None) -> Optional[str]:
        """Block up to `timeout` seconds waiting for a job_id.
        Returns None on timeout (used by workers to periodically check
        for a shutdown signal without blocking forever)."""
