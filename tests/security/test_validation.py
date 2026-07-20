"""
Edge-layer validation tests.

Phase 1 explicitly requires proof that a malformed fixture never reaches
cv2.imread/cv2.imdecode — this is that proof. Before this restructuring,
packages/security did not exist at all; validation lived inline in the
router and dimension checks happened only after a full engine-side
decode (see the discovery audit, finding §4).
"""
from unittest.mock import patch

import pytest

from packages.security.sanitization import safe_filename, strip_exif
from packages.security.validation import ValidationError, validate_upload

from tests.fixtures.synthetic_images import make_synthetic_document_photo


def test_valid_upload_passes():
    result = validate_upload(make_synthetic_document_photo(), "image/jpeg")
    assert result.width > 0
    assert result.height > 0


def test_rejects_unsupported_content_type():
    with pytest.raises(ValidationError, match="content type"):
        validate_upload(make_synthetic_document_photo(), "application/pdf")


def test_rejects_empty_file():
    with pytest.raises(ValidationError, match="Empty"):
        validate_upload(b"", "image/jpeg")


def test_rejects_oversized_byte_count():
    from packages.config.settings import settings

    oversized = b"\x00" * (settings.max_upload_bytes + 1)
    with pytest.raises(ValidationError, match="exceeds maximum allowed size"):
        validate_upload(oversized, "image/jpeg")


def test_rejects_corrupt_file_without_touching_cv2():
    """The core Phase 1 requirement: a malformed fixture must be
    rejected by validate_upload WITHOUT cv2.imdecode ever being called.
    Patches cv2.imdecode to explode if invoked, proving the rejection
    happens purely from the Pillow header probe."""
    with patch("cv2.imdecode", side_effect=AssertionError("cv2.imdecode must not be called")):
        with pytest.raises(ValidationError, match="Could not identify image format"):
            validate_upload(b"not-an-image-at-all-just-garbage-bytes", "image/jpeg")


def test_rejects_oversized_dimensions_before_full_decode():
    """A crafted, dimensionally-huge image must be rejected from its
    header alone — this is the fix for the audit's decompression-bomb
    finding. cv2.imdecode must never be reached."""
    import io

    from PIL import Image

    huge = Image.new("RGB", (9000, 100), color=(255, 255, 255))
    buf = io.BytesIO()
    huge.save(buf, format="JPEG")

    with patch("cv2.imdecode", side_effect=AssertionError("cv2.imdecode must not be called")):
        with pytest.raises(ValidationError, match="exceeds safety ceiling"):
            validate_upload(buf.getvalue(), "image/jpeg")


def test_strip_exif_produces_a_valid_re_decodable_image():
    original = make_synthetic_document_photo()
    cleaned = strip_exif(original)

    # Round-trips through the engine's own validation, proving the
    # sanitized bytes are still a usable image, not just "doesn't crash".
    result = validate_upload(cleaned, "image/jpeg")
    assert result.width > 0


def test_safe_filename_ignores_path_traversal_attempts():
    name = safe_filename("../../../etc/passwd.jpg")
    assert ".." not in name
    assert "/" not in name
    assert name.endswith(".jpg")


def test_safe_filename_handles_missing_name():
    name = safe_filename(None)
    assert name.endswith(".jpg")
