"""
Production storage backend — any S3-compatible object store.

Implemented against boto3's S3 client with a configurable `endpoint_url`,
which is the one detail that makes this work identically against real AWS
S3, MinIO (self-hosted), Cloudflare R2, or DigitalOcean Spaces: all of them
speak the S3 API, so only the endpoint and credentials change between
them, never this code.

This class implements the exact same StorageBackend interface as
FilesystemStorage — JobService, Worker, and every router remain unaware
that anything changed when this backend is selected via
DOCSCANNER_STORAGE_BACKEND=s3.
"""
import hashlib
from typing import List, Optional

from .backend import ObjectMetadata, StorageBackend

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:  # pragma: no cover - optional dependency until Phase 3/4
    boto3 = None
    ClientError = Exception


class S3CompatibleStorage(StorageBackend):
    def __init__(
        self,
        bucket: str,
        region: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
    ):
        if boto3 is None:
            raise RuntimeError(
                "The 'boto3' package is required for S3CompatibleStorage. "
                "Install it with `pip install boto3` before selecting "
                "DOCSCANNER_STORAGE_BACKEND=s3."
            )
        self.bucket = bucket
        self._client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,  # None -> real AWS S3; set -> MinIO/R2/Spaces
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )

    def save(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        kwargs = {"Bucket": self.bucket, "Key": key, "Body": data}
        if content_type:
            kwargs["ContentType"] = content_type
        self._client.put_object(**kwargs)
        return key

    def load(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise FileNotFoundError(f"No such object: {key}") from e
            raise

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
                return False
            raise

    def delete(self, key: str) -> None:
        # S3's delete_object is already idempotent — no error on a missing key.
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def stat(self, key: str) -> Optional[ObjectMetadata]:
        try:
            head = self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
                return None
            raise
        # S3 ETag is an MD5 for non-multipart uploads, not SHA-256, and is
        # unreliable for multipart ones — so checksum integrity is computed
        # from a real body read at write time (see migration tool) rather
        # than trusted from ETag here.
        return ObjectMetadata(
            key=key,
            size_bytes=head["ContentLength"],
            content_type=head.get("ContentType"),
            checksum_sha256=head.get("Metadata", {}).get("sha256"),
        )

    def list_keys(self, prefix: str) -> List[str]:
        keys = []
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                keys.append(obj["Key"])
        return sorted(keys)

    def get_url(self, key: str, expires_in_seconds: int = 3600) -> Optional[str]:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in_seconds,
        )

    def save_with_checksum(self, key: str, data: bytes, content_type: Optional[str] = None) -> str:
        """Used by the migration tool: stores a SHA-256 alongside the
        object as user metadata, so integrity can be verified without
        depending on S3's ETag semantics (see note in `stat()`)."""
        checksum = hashlib.sha256(data).hexdigest()
        kwargs = {
            "Bucket": self.bucket,
            "Key": key,
            "Body": data,
            "Metadata": {"sha256": checksum},
        }
        if content_type:
            kwargs["ContentType"] = content_type
        self._client.put_object(**kwargs)
        return key
