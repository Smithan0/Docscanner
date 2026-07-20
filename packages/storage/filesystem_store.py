"""MVP storage backend — local filesystem. Swappable for an S3-compatible
backend in production behind the same StorageBackend interface (see
S3CompatibleStorage in s3_backend.py)."""
import hashlib
import mimetypes
from pathlib import Path
from typing import List, Optional

from .backend import ObjectMetadata, StorageBackend


class FilesystemStorage(StorageBackend):
    def __init__(self, root_dir: str):
        self.root = Path(root_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        # Guard against path traversal even though keys are currently
        # generated server-side from job_id — never trust a key blindly.
        safe_key = key.replace("..", "").lstrip("/")
        path = self.root / safe_key
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def save(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        path = self._resolve(key)
        path.write_bytes(data)
        # Filesystem has no native content-type metadata; sidecar file is
        # the simplest MVP-appropriate way to preserve it for stat() without
        # introducing a database dependency into what is meant to be the
        # simplest possible backend.
        if content_type:
            path.with_suffix(path.suffix + ".contenttype").write_text(content_type)
        return str(path)

    def load(self, key: str) -> bytes:
        path = self._resolve(key)
        if not path.exists():
            raise FileNotFoundError(f"No such object: {key}")
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()

    def delete(self, key: str) -> None:
        path = self._resolve(key)
        path.unlink(missing_ok=True)
        sidecar = path.with_suffix(path.suffix + ".contenttype")
        sidecar.unlink(missing_ok=True)

    def stat(self, key: str) -> Optional[ObjectMetadata]:
        path = self._resolve(key)
        if not path.exists():
            return None
        data = path.read_bytes()
        sidecar = path.with_suffix(path.suffix + ".contenttype")
        content_type = sidecar.read_text() if sidecar.exists() else mimetypes.guess_type(key)[0]
        return ObjectMetadata(
            key=key,
            size_bytes=path.stat().st_size,
            content_type=content_type,
            checksum_sha256=hashlib.sha256(data).hexdigest(),
        )

    def list_keys(self, prefix: str) -> List[str]:
        prefix_path = self._resolve(prefix) if prefix else self.root
        base = prefix_path if prefix_path.is_dir() else prefix_path.parent
        if not base.exists():
            return []
        keys = []
        for p in base.rglob("*"):
            if p.is_file() and not p.name.endswith(".contenttype"):
                rel = p.relative_to(self.root).as_posix()
                if rel.startswith(prefix):
                    keys.append(rel)
        return sorted(keys)

    def get_url(self, key: str, expires_in_seconds: int = 3600) -> Optional[str]:
        # No native concept of a signed URL on a local filesystem. Callers
        # must fall back to streaming bytes through an API endpoint in this
        # backend — this explicit None is what forces that fallback path to
        # exist rather than being silently skipped in dev and only
        # discovered missing once S3 is already in production.
        return None
