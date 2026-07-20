"""
Phase 3 queue backend: Redis-based, shared across multiple worker
processes/machines — this is what InMemoryQueue cannot do.

Implements the same QueueBackend interface as InMemoryQueue so nothing in
JobService or the worker loop changes when this is swapped in via
DOCSCANNER_QUEUE_BACKEND=redis. Only app/core/container.py's composition
logic changes.

Reliability note (important difference from the in-memory MVP):
A plain Redis list with LPUSH/BRPOP gives at-most-once delivery — if a
worker crashes after popping a job_id but before finishing it, that job_id
is gone from the queue forever even though the work was never done. This
implementation instead uses the "reliable queue" pattern:
BRPOPLPUSH pending_key -> processing_key, so a popped job_id is moved to a
processing list rather than deleted outright. A separate reaper process
(or JobService's stale-job sweeper, see worker/sweeper.py) can then scan
the processing list for entries whose job has been stuck in PROCESSING
past a threshold, and re-push them onto the pending list for another
worker to pick up. ack() removes the job_id from the processing list once
it is genuinely finished, whether COMPLETED or terminally FAILED.

This module requires the `redis` package (`pip install redis`) and a
running Redis instance — it is not exercised in the MVP smoke tests, which
run entirely against InMemoryQueue.
"""
from typing import Optional

from .backend import QueueBackend

try:
    import redis
except ImportError:  # pragma: no cover - optional dependency for Phase 3
    redis = None


class RedisQueue(QueueBackend):
    def __init__(self, redis_url: str, queue_name: str = "docscanner:jobs"):
        if redis is None:
            raise RuntimeError(
                "The 'redis' package is required for RedisQueue. Install it with "
                "`pip install redis` before selecting DOCSCANNER_QUEUE_BACKEND=redis."
            )
        self._client = redis.Redis.from_url(redis_url)
        self._pending_key = queue_name
        self._processing_key = f"{queue_name}:processing"

    def enqueue(self, job_id: str) -> None:
        self._client.lpush(self._pending_key, job_id)

    def dequeue(self, timeout: Optional[float] = None) -> Optional[str]:
        # BRPOPLPUSH atomically moves job_id from pending -> processing so a
        # crashed worker's in-flight job is recoverable by the sweeper rather
        # than silently lost.
        #
        # Bug found via testing during the apps/+packages/ restructuring:
        # this previously did `timeout=int(timeout or 0) or None`, which
        # truncates any timeout below 1.0 seconds to int(0) and then to
        # None — meaning a sub-second dequeue_timeout (fine for
        # InMemoryQueue) would make this block forever instead of
        # returning promptly. Redis (6.0+) and redis-py both accept float
        # timeouts directly; passing timeout through untouched fixes it.
        # timeout=None or 0 still means "block indefinitely", matching
        # Redis's own BRPOPLPUSH semantics.
        redis_timeout = timeout if timeout else 0
        result = self._client.brpoplpush(
            self._pending_key, self._processing_key, timeout=redis_timeout
        )
        return result.decode("utf-8") if result is not None else None

    def ack(self, job_id: str) -> None:
        """Remove a job_id from the processing list once it has reached a
        terminal state (COMPLETED or FAILED). Not part of the base
        QueueBackend interface since InMemoryQueue has no equivalent
        concept — callers should check `hasattr(queue, "ack")` or branch
        on backend type, which is exactly the kind of seam that belongs in
        the worker's finalize step, not scattered through business logic.
        """
        self._client.lrem(self._processing_key, 1, job_id)

    def requeue_stale(self, job_id: str) -> None:
        """Move a job_id from processing back to pending — used by the
        stale-job sweeper when a worker appears to have crashed mid-job."""
        self._client.lrem(self._processing_key, 1, job_id)
        self._client.lpush(self._pending_key, job_id)
