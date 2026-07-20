"""
Abstract storage backend for all binary artifacts DocScanner produces:
raw uploads, corrected images, generated PDFs, and extracted OCR text.

Job records (JobRepository) store only an opaque `key` string for each
artifact, never a filesystem path or a bucket URL directly — that is what
allows FilesystemStorage (MVP) to be swapped for an S3-compatible backend
in production without touching the job schema, JobService, or any router.

Every method here is backend-agnostic by design: no method signature
mentions "path", "bucket", or "endpoint" — those are implementation
details of a specific backend, not part of the contract callers depend on.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class ObjectMetadata:
    """Returned by `stat()` — lets callers check size/content-type without
    downloading the object body, useful for validation and for populating
    JobRecord's storage-tracking fields (see metadata schema)."""

    key: str
    size_bytes: int
    content_type: Optional[str]
    checksum_sha256: Optional[str]


class StorageBackend(ABC):
    @abstractmethod
    def save(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        """Write `data` under `key`. Returns a backend-specific reference
        (a local path for FilesystemStorage, the key itself for S3) —
        callers should treat the return value as opaque and persist the
        `key` they passed in, not this return value, in job metadata."""

    @abstractmethod
    def load(self, key: str) -> bytes:
        """Read the full object body. Raises FileNotFoundError (or the
        backend's native not-found error) if `key` doesn't exist."""

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def delete(self, key: str) -> None:
        """Idempotent — deleting a key that doesn't exist is not an error.
        Needed for retention policies and tenant data-deletion requests."""

    @abstractmethod
    def stat(self, key: str) -> Optional[ObjectMetadata]:
        """Metadata without a body fetch. Returns None if the key doesn't exist."""

    @abstractmethod
    def list_keys(self, prefix: str) -> List[str]:
        """List all keys under a prefix — used by the migration tool and
        by tenant-scoped bulk operations (export, deletion)."""

    @abstractmethod
    def get_url(self, key: str, expires_in_seconds: int = 3600) -> Optional[str]:
        """A URL the client can use to fetch the object directly, bypassing
        the API process. Returns None for backends with no such concept
        (FilesystemStorage in dev) — callers must have a fallback (e.g.
        streaming the bytes through an API endpoint) for that case.
        """
