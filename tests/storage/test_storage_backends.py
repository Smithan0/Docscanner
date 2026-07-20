"""
Storage backend parity tests: FilesystemStorage, S3CompatibleStorage
(mocked via moto), and the checksum-verified migration tool between
them.

Relocated from the original flat storage_test.py during the
apps/+packages/ restructuring; behavior and assertions unchanged, only
import paths and pytest tmp_path usage instead of hardcoded /tmp paths.
"""
import hashlib

import boto3
from moto import mock_aws

from packages.storage.filesystem_store import FilesystemStorage
from packages.storage.migrate import migrate
from packages.storage.s3_store import S3CompatibleStorage


def test_filesystem_backend(tmp_path):
    fs = FilesystemStorage(str(tmp_path / "fs_storage_test"))

    fs.save("tenantA/job1/input.jpg", b"fake-image-bytes", content_type="image/jpeg")
    fs.save("tenantA/job1/output.pdf", b"fake-pdf-bytes", content_type="application/pdf")
    fs.save("tenantB/job2/input.jpg", b"other-tenant-bytes", content_type="image/jpeg")

    assert fs.exists("tenantA/job1/input.jpg")
    assert not fs.exists("tenantA/job1/nonexistent.jpg")
    assert fs.load("tenantA/job1/input.jpg") == b"fake-image-bytes"

    meta = fs.stat("tenantA/job1/input.jpg")
    assert meta.size_bytes == len(b"fake-image-bytes")
    assert meta.content_type == "image/jpeg"
    assert meta.checksum_sha256 == hashlib.sha256(b"fake-image-bytes").hexdigest()

    keys = fs.list_keys("tenantA/")
    assert keys == ["tenantA/job1/input.jpg", "tenantA/job1/output.pdf"]

    assert fs.get_url("tenantA/job1/input.jpg") is None  # documented fallback behavior

    fs.delete("tenantA/job1/input.jpg")
    assert not fs.exists("tenantA/job1/input.jpg")
    fs.delete("tenantA/job1/input.jpg")  # idempotent - must not raise


@mock_aws
def test_s3_backend():
    bucket = "docscanner-test-bucket"
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=bucket)

    s3 = S3CompatibleStorage(bucket=bucket, region="us-east-1")

    s3.save("tenantA/job1/input.jpg", b"fake-image-bytes", content_type="image/jpeg")
    assert s3.exists("tenantA/job1/input.jpg")
    assert not s3.exists("tenantA/job1/missing.jpg")
    assert s3.load("tenantA/job1/input.jpg") == b"fake-image-bytes"

    try:
        s3.load("tenantA/job1/missing.jpg")
        raise AssertionError("expected FileNotFoundError")
    except FileNotFoundError:
        pass

    s3.save_with_checksum("tenantA/job1/output.pdf", b"fake-pdf-bytes", content_type="application/pdf")
    meta = s3.stat("tenantA/job1/output.pdf")
    assert meta.checksum_sha256 == hashlib.sha256(b"fake-pdf-bytes").hexdigest()

    url = s3.get_url("tenantA/job1/input.jpg")
    assert url.startswith("http")

    keys = s3.list_keys("tenantA/")
    assert keys == ["tenantA/job1/input.jpg", "tenantA/job1/output.pdf"]

    s3.delete("tenantA/job1/input.jpg")
    assert not s3.exists("tenantA/job1/input.jpg")


@mock_aws
def test_migration_tool(tmp_path):
    source = FilesystemStorage(str(tmp_path / "fs_migration_source"))

    fixtures = {
        "tenantA/job1/input.jpg": b"tenant-a-job1-input",
        "tenantA/job1/output.pdf": b"tenant-a-job1-pdf",
        "tenantA/job1/text.txt": b"tenant a extracted text",
        "tenantB/job2/input.jpg": b"tenant-b-job2-input",
    }
    for key, data in fixtures.items():
        source.save(key, data)

    bucket = "docscanner-migration-target"
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=bucket)
    destination = S3CompatibleStorage(bucket=bucket, region="us-east-1")

    summary = migrate(source, destination, prefix="")
    assert summary["total"] == len(fixtures)
    assert len(summary["succeeded"]) == len(fixtures)
    assert len(summary["failed"]) == 0

    for key, data in fixtures.items():
        assert destination.load(key) == data, f"mismatch for {key}"
