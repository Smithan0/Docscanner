"""
Engine smoke tests — happy path, detection-fallback path, and corrupt/
empty-input paths, all asserting the no-exception contract holds.

Converted from the original standalone smoke_test.py script into proper
pytest functions during the apps/+packages/ restructuring; behavior is
unchanged, only the harness.
"""
from packages.engine import DocumentScannerEngine

from tests.fixtures.synthetic_images import make_blank_noise_image, make_synthetic_document_photo


def test_happy_path_synthetic_document():
    engine = DocumentScannerEngine()
    result = engine.process(make_synthetic_document_photo())

    assert result.success is True
    assert result.pdf_bytes
    assert result.extracted_text
    assert result.ocr_confidence > 0


def test_detection_fallback_on_noise_image():
    """No detectable document quadrilateral — should fall back to
    full-frame processing rather than failing outright."""
    engine = DocumentScannerEngine()
    result = engine.process(make_blank_noise_image())

    assert result.success is True
    assert result.pdf_bytes is not None


def test_corrupt_input_returns_structured_failure_not_exception():
    engine = DocumentScannerEngine()
    result = engine.process(b"this-is-not-an-image-at-all")

    assert result.success is False
    assert result.errors


def test_empty_input_returns_structured_failure_not_exception():
    engine = DocumentScannerEngine()
    result = engine.process(b"")

    assert result.success is False
    assert result.errors
