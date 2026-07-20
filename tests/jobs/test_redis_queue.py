"""
RedisQueue tests, backed by fakeredis rather than a live Redis instance.

The original code shipped without test coverage for this module (its own
docstring said as much: "not exercised in the MVP smoke tests, which run
entirely against InMemoryQueue"). Added during the apps/+packages/
restructuring — fakeredis was already a listed dependency (memory: "tests
use parametrization for backend parity... tested identically via
fakeredis"), it just hadn't been wired up to this module yet.
"""
import fakeredis
import pytest

from packages.queue.redis_queue import RedisQueue


@pytest.fixture
def queue(monkeypatch):
    fake_client = fakeredis.FakeStrictRedis()

    def fake_from_url(url, *args, **kwargs):
        return fake_client

    monkeypatch.setattr("redis.Redis.from_url", staticmethod(fake_from_url))
    return RedisQueue(redis_url="redis://fake:6379/0")


def test_enqueue_dequeue_round_trip(queue):
    queue.enqueue("job-1")
    assert queue.dequeue(timeout=1) == "job-1"


def test_dequeue_on_empty_queue_returns_none(queue):
    assert queue.dequeue(timeout=0.1) is None


def test_dequeue_moves_job_to_processing_until_acked(queue):
    """This is the whole point of the reliable-queue (BRPOPLPUSH) pattern:
    a dequeued-but-not-yet-acked job must still be visible in the
    processing list, recoverable if the worker crashes."""
    queue.enqueue("job-2")
    dequeued = queue.dequeue(timeout=1)
    assert dequeued == "job-2"

    processing = queue._client.lrange(queue._processing_key, 0, -1)
    assert b"job-2" in processing

    queue.ack("job-2")
    processing_after_ack = queue._client.lrange(queue._processing_key, 0, -1)
    assert b"job-2" not in processing_after_ack


def test_requeue_stale_moves_job_back_to_pending(queue):
    queue.enqueue("job-3")
    queue.dequeue(timeout=1)  # moves job-3 into processing

    queue.requeue_stale("job-3")

    processing = queue._client.lrange(queue._processing_key, 0, -1)
    assert b"job-3" not in processing
    assert queue.dequeue(timeout=1) == "job-3"
