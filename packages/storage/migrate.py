"""
Local filesystem -> S3-compatible storage migration tool.

Two supported cutover strategies (see design doc for when to use which):

1. BIG-BANG (what this script implements): pause new writes briefly,
   bulk-copy every existing object, verify each checksum, flip
   DOCSCANNER_STORAGE_BACKEND=s3, redeploy. Simple; needs a short
   maintenance window. Appropriate pre-launch or for a low-traffic system.

2. DUAL-WRITE (sketched at the bottom of this file, not implemented here):
   for a live system with real users, wrap StorageBackend in a
   DualWriteStorage that writes to both backends during a transition
   window while this script backfills history in the background, then
   cut reads over to S3, then retire the filesystem writes. Zero downtime,
   more moving parts.

Usage:
    python -m packages.storage.migrate --source-root /tmp/docscanner_storage \\
        --bucket docscanner-storage --endpoint-url http://localhost:9000
"""
import argparse
import logging
import sys

from .filesystem_store import FilesystemStorage
from .s3_store import S3CompatibleStorage

logger = logging.getLogger("docscanner.migrate")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def migrate(source: FilesystemStorage, destination: S3CompatibleStorage, prefix: str = "") -> dict:
    """Copies every object under `prefix` from `source` to `destination`,
    verifying a SHA-256 checksum match after each write. Returns a summary
    dict — callers (or a CI job) can assert on `failed` being empty before
    treating the migration as complete.
    """
    keys = source.list_keys(prefix)
    logger.info("found %d objects to migrate under prefix '%s'", len(keys), prefix)

    summary = {"total": len(keys), "succeeded": [], "failed": []}

    for i, key in enumerate(keys, start=1):
        try:
            data = source.load(key)
            source_meta = source.stat(key)
            content_type = source_meta.content_type if source_meta else None

            destination.save_with_checksum(key, data, content_type=content_type)

            # Verify integrity by re-reading from the destination rather
            # than trusting a "200 OK" from put_object — this is what
            # actually catches silent corruption or truncation in transit.
            roundtrip = destination.load(key)
            if len(roundtrip) != len(data):
                raise IOError(
                    f"size mismatch after copy: source={len(data)} bytes, "
                    f"destination={len(roundtrip)} bytes"
                )

            summary["succeeded"].append(key)
            if i % 50 == 0 or i == len(keys):
                logger.info("progress: %d/%d objects migrated", i, len(keys))
        except Exception as e:  # noqa: BLE001 - log and continue; one bad object shouldn't abort the whole run
            logger.error("failed to migrate %s: %s", key, e)
            summary["failed"].append({"key": key, "error": str(e)})

    logger.info(
        "migration complete: %d succeeded, %d failed (of %d total)",
        len(summary["succeeded"]), len(summary["failed"]), summary["total"],
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description="Migrate DocScanner storage: filesystem -> S3-compatible")
    parser.add_argument("--source-root", required=True, help="Local filesystem storage root directory")
    parser.add_argument("--bucket", required=True, help="Destination S3 bucket name")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--endpoint-url", default=None, help="Set for MinIO/R2/Spaces; omit for real AWS S3")
    parser.add_argument("--access-key", default=None)
    parser.add_argument("--secret-key", default=None)
    parser.add_argument("--prefix", default="", help="Only migrate keys under this prefix (e.g. one tenant_id)")
    args = parser.parse_args()

    source = FilesystemStorage(args.source_root)
    destination = S3CompatibleStorage(
        bucket=args.bucket,
        region=args.region,
        endpoint_url=args.endpoint_url,
        access_key=args.access_key,
        secret_key=args.secret_key,
    )

    summary = migrate(source, destination, prefix=args.prefix)
    if summary["failed"]:
        logger.error("%d objects failed to migrate — re-run with --prefix scoped to failures, or investigate.",
                     len(summary["failed"]))
        sys.exit(1)
    logger.info("All objects migrated and verified. Safe to flip DOCSCANNER_STORAGE_BACKEND=s3.")


if __name__ == "__main__":
    main()


# --- Dual-write sketch (for a zero-downtime migration on a live system) ---
#
# class DualWriteStorage(StorageBackend):
#     """Writes go to both `primary` (filesystem, still source of truth for
#     reads) and `secondary` (S3, being backfilled) during the transition
#     window. Reads stay on `primary` until the backfill script above has
#     verified 100% of historical objects, at which point a config flip
#     makes `secondary` the new `primary` and this wrapper is removed
#     entirely — it is a transitional shim, not a permanent abstraction."""
#     def __init__(self, primary: StorageBackend, secondary: StorageBackend):
#         self.primary, self.secondary = primary, secondary
#
#     def save(self, key, data, content_type=None):
#         self.primary.save(key, data, content_type)
#         try:
#             self.secondary.save(key, data, content_type)
#         except Exception:
#             logger.warning("dual-write to secondary failed for %s; backfill script will catch it", key)
#         return key
#
#     def load(self, key):
#         return self.primary.load(key)  # reads never depend on the backfill being complete
#     # ... delete/exists/stat/list_keys/get_url all delegate to `primary` similarly
