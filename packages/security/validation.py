"""
Edge-layer input validation — runs before any bytes reach the engine.

This is the fix for a real gap surfaced during the discovery audit:
dimension checking previously lived inside
packages/engine/stages/preprocessing.py, AFTER cv2.imdecode() had
already fully decoded the image into memory. A crafted oversized image
paid the full decode cost before being rejected — exactly the
decompression-bomb exposure the "validate before decode" principle
exists to prevent.

This module uses Pillow's lazy header read (`Image.open(...).size`) to
get pixel dimensions WITHOUT decoding full pixel data, so rejection is
cheap even for a maliciously large file.

Note: packages/engine/stages/preprocessing.py keeps its own internal
dimension check too. That's intentional, not redundant — the engine is
designed to be safely callable on its own (a CLI script, a notebook, a
future non-HTTP caller), so it must not depend on an upstream validator
having already run. This module is what makes rejection *cheap* for the
primary (HTTP upload) path; the engine's check is what keeps the engine
itself safe regardless of caller.
"""
import io
from dataclasses import dataclass
from typing import Optional

from PIL import Image, UnidentifiedImageError

from packages.config.settings import settings

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/heic", "image/webp"}


class ValidationError(Exception):
    """Raised when an upload fails edge validation. Callers (routers)
    are expected to catch this and translate it into an HTTP 400 — this
    module has no FastAPI/HTTP dependency itself, so it stays usable
    from a CLI tool or a test without pulling in the web framework."""


@dataclass
class ValidatedUpload:
    content_type: str
    size_bytes: int
    width: int
    height: int


def validate_upload(image_bytes: bytes, content_type: Optional[str]) -> ValidatedUpload:
    """Runs every check BEFORE any full-resolution decode happens.
    Raises ValidationError with a caller-facing message on the first
    failure; returns basic metadata on success."""

    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError(f"Unsupported content type: {content_type}")

    if not image_bytes:
        raise ValidationError("Empty file upload.")

    size_bytes = len(image_bytes)
    if size_bytes > settings.max_upload_bytes:
        raise ValidationError(
            f"File exceeds maximum allowed size of {settings.max_upload_bytes} bytes."
        )

    # Header-only probe: Pillow reads just enough of the file to report
    # dimensions without decoding full pixel data — this is the cheap
    # rejection path a direct cv2.imdecode() cannot offer.
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
    except UnidentifiedImageError as e:
        raise ValidationError("Could not identify image format — corrupt or unsupported file.") from e
    except Exception as e:  # noqa: BLE001 - any Pillow-level header-parse failure is a rejection
        raise ValidationError(f"Image failed validation: {e}") from e

    if max(width, height) > settings.max_input_dimension:
        raise ValidationError(
            f"Image dimension {max(width, height)}px exceeds safety ceiling of "
            f"{settings.max_input_dimension}px."
        )

    return ValidatedUpload(content_type=content_type, size_bytes=size_bytes, width=width, height=height)
