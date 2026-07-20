"""
Abstract job metadata store.

This is the coordination point between the (stateless) API layer and the
(stateless) worker pool: neither holds job state in memory beyond a single
request/task; both always read/write through this repository.

Concrete implementations: `memory_store.InMemoryJobRepository` (MVP).
Phase 3 replaces this with a Postgres-backed implementation behind the
exact same abstract interface — no router, service, or worker code
changes when that swap happens.

NOTE ON NAMING: Blueprint V2 refers to this file/interface as
`JobStore`, with an additional transition-history contract
(`record_transition()`/`get_history()`) that isn't implemented here.
This restructuring pass relocates and reconciles existing code — it
does not add new capabilities. Transition history is a real, separate
gap; it's called out in the accompanying summary as a candidate for the
next round of work rather than silently added here.
"""
from abc import ABC, abstractmethod
from typing import List, Optional

from .models import JobRecord, JobStatus


class JobRepository(ABC):
    @abstractmethod
    def create(self, job: JobRecord) -> None: ...

    @abstractmethod
    def get(self, job_id: str) -> Optional[JobRecord]: ...

    @abstractmethod
    def update(self, job_id: str, **fields) -> Optional[JobRecord]: ...

    @abstractmethod
    def list_stale(self, status: JobStatus, older_than_seconds: float) -> List[JobRecord]:
        """Jobs sitting in `status` whose `updated_at` is older than
        `older_than_seconds` ago. Used exclusively by StaleJobSweeper.

        This exists on the interface (rather than the sweeper reaching
        into a concrete implementation's internals) so any future backend
        — Postgres, Redis-backed — can implement it with a proper query
        instead of a full in-memory scan.
        """
