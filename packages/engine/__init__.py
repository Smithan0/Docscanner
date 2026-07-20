"""
DocScanner Processing Engine.

Framework-agnostic image -> (corrected image, text, PDF) pipeline.
No HTTP, no queue, no database code lives in this package — it is designed
to be imported identically by a Celery worker, a FastAPI background task,
an AWS Lambda handler, or a bare CLI script. `apps/worker/processor.py` is
the only application module allowed to import this package.

Typical usage:

    from packages.engine import DocumentScannerEngine, PipelineConfig

    engine = DocumentScannerEngine(PipelineConfig(max_working_dimension=800))
    result = engine.process(image_bytes)

    if result.success:
        ...  # result.pdf_bytes, result.extracted_text, result.ocr_confidence
    else:
        ...  # result.errors
"""

from .exceptions import (
    DocScannerError,
    DocumentDetectionError,
    ImageTooLargeError,
    InvalidImageError,
    OCRExtractionError,
    PDFGenerationError,
    PerspectiveCorrectionError,
)
from .models import DetectionResult, OCRResult, PipelineConfig, ProcessingResult, StageStatus
from .pipeline import DocumentScannerEngine

__all__ = [
    "DocumentScannerEngine",
    "PipelineConfig",
    "ProcessingResult",
    "DetectionResult",
    "OCRResult",
    "StageStatus",
    "DocScannerError",
    "InvalidImageError",
    "ImageTooLargeError",
    "DocumentDetectionError",
    "PerspectiveCorrectionError",
    "OCRExtractionError",
    "PDFGenerationError",
]
