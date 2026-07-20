"""
Environment-driven settings. This is the only module in the application
that reads environment variables directly — every other module receives
configuration through this object, never through `os.environ` directly.

Migrated to pydantic-settings (from a hand-rolled frozen dataclass) to
match the documented tech stack decision. Field names and env var names
are unchanged from the prior implementation — this is a mechanical swap,
not a config redesign.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCSCANNER_", frozen=True)

    # -- Storage backend selection --
    storage_backend: str = "filesystem"  # "filesystem" | "s3"
    storage_root: str = "/tmp/docscanner_storage"

    # S3-compatible settings — endpoint_url left empty targets real AWS S3;
    # set it to a MinIO/R2/Spaces endpoint to target those instead.
    s3_bucket: str = "docscanner-storage"
    s3_region: str = "us-east-1"
    s3_endpoint_url: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""

    # -- Queue backend selection --
    queue_backend: str = "memory"  # "memory" | "redis"
    redis_url: str = "redis://localhost:6379/0"

    # -- Worker topology --
    # "colocated" (default): apps/api's lifespan starts the worker pool
    # in-process as background threads. Required when queue_backend or
    # storage_backend is "memory", since those backends are process-local
    # and a separate `apps/worker` process would never see them.
    # "standalone": apps/api does not start a worker pool at all; run
    # `python -m apps.worker.main` as an independent process instead.
    # Only meaningful once queue_backend/storage_backend are non-memory
    # (e.g. redis + filesystem, or redis + s3).
    worker_mode: str = "colocated"
    worker_pool_size: int = 2
    worker_dequeue_timeout_seconds: float = 1.0

    # -- Stale-job sweeper --
    stale_job_sweep_interval_seconds: float = 30.0
    stale_job_threshold_seconds: float = 120.0

    # -- Upload limits (edge validation, packages/security) --
    max_upload_bytes: int = 15 * 1024 * 1024
    max_input_dimension: int = 4000  # longest edge, in pixels — decompression-bomb guard


settings = Settings()
