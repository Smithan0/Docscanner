"""
FastAPI dependency providers — the seam between HTTP request handling
and the composition root. Routers depend on these, never on
apps.api.container directly.

Reconstructed for the apps/+packages/ restructuring: the original
export referenced `app.api.v1.deps.get_service` and `.get_tenant_id`
from both routers, but the file itself wasn't present in what was
provided. `get_service`'s signature is inferred from router usage
alone. `get_tenant_id` is reconstructed from stronger evidence:
tests/integration/test_end_to_end.py asserts that a request with
`x-api-key: tenant-beta` cannot see a job created under
`x-api-key: tenant-alpha` (expects 404) — so tenant_id must be read
from that header, not hardcoded to a single constant as an initial
draft of this file assumed.

This is NOT authentication (no signature/token verification happens —
the Engineering Charter defers real identity to Phase 8+). It's an
opaque per-request ownership key, matching packages/storage's
{tenant_id}/{job_id}/artifact namespace convention. A missing header
falls back to a fixed default so the API stays usable without a key
during local/manual testing.
"""
from fastapi import Header

from .container import get_job_service
from .services.job_service import JobService

_DEFAULT_TENANT_ID = "default"


def get_tenant_id(x_api_key: str = Header(default=_DEFAULT_TENANT_ID)) -> str:
    return x_api_key


def get_service() -> JobService:
    return get_job_service()
