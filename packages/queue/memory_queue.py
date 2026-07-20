"""
MVP queue backend: a thread-safe FIFO queue backed by the stdlib
queue.Queue, shared between the API process's request handlers and the
worker threads running in the same process.

Explicit limitation: this queue lives in process memory. It does not
survive a process restart, and it cannot be shared across multiple
processes or machines. That gap is precisely what RedisQueue (Phase 3)
fills, behind this same QueueBackend interface — enqueue()/dequeue()
callers never need to know which one is in use.
"""
import queue as stdlib_queue
from typing import Optional

from .backend import QueueBackend


class InMemoryQueue(QueueBackend):
    def __init__(self, maxsize: int = 0):
        self._q: "stdlib_queue.Queue[str]" = stdlib_queue.Queue(maxsize=maxsize)

    def enqueue(self, job_id: str) -> None:
        self._q.put(job_id)

    def dequeue(self, timeout: Optional[float] = None) -> Optional[str]:
        try:
            return self._q.get(timeout=timeout)
        except stdlib_queue.Empty:
            return None
