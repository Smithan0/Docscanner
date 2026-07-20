"""
Upload sanitization — strips metadata and produces safe storage keys.

Runs after validation.py has already accepted an upload, before the
bytes are written to storage or handed to the engine.
"""
import io
import re
import uuid
from typing import Optional

from PIL import Image

_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9_.-]")


def strip_exif(image_bytes: bytes) -> bytes:
    """Re-encodes the image without EXIF metadata. GPS coordinates and
    device identifiers embedded in phone-camera photos are exactly the
    kind of thing that shouldn't silently ride along into stored
    artifacts or generated PDFs.

    Pillow only re-embeds EXIF on save if it's explicitly passed via the
    `exif=` kwarg — a plain re-save of an already-decoded image already
    drops it, without needing a manual pixel-by-pixel copy."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        img.load()  # force full decode before the source buffer goes out of scope
        buffer = io.BytesIO()
        save_format = img.format or "JPEG"
        img.save(buffer, format=save_format)
        return buffer.getvalue()


def safe_filename(original_name: Optional[str] = None, fallback_ext: str = "jpg") -> str:
    """Never trusts a client-supplied filename directly — always returns
    a generated name, keeping only a sanitized extension for
    readability. Storage keys are already namespaced by
    tenant_id/job_id (see JobService.create_job), so this only needs to
    guard against a malicious extension or embedded path separators, not
    guarantee global uniqueness on its own."""
    ext = fallback_ext
    if original_name and "." in original_name:
        candidate = original_name.rsplit(".", 1)[-1].lower()
        candidate = _UNSAFE_FILENAME_CHARS.sub("", candidate)
        if candidate and len(candidate) <= 5:
            ext = candidate
    return f"{uuid.uuid4()}.{ext}"
