"""
Exception hierarchy for the DocScanner Processing Engine.

Design principle: distinguish FATAL failures (input is unusable, processing
cannot continue at all) from RECOVERABLE failures (a single stage degraded,
but the pipeline can still produce a useful partial result).

DocumentScannerEngine (the orchestrator) relies on this distinction to decide
whether to abort a job outright or fall back to a degraded path and keep
going. This is what allows the engine to return *something* useful for a
blurry photo or a low-confidence OCR pass, instead of failing the whole job.
"""


class DocScannerError(Exception):
    """Base class for all engine-level errors."""


class InvalidImageError(DocScannerError):
    """Input bytes cannot be decoded into a valid image at all.

    FATAL — there is no image to process, so the pipeline cannot produce
    any output, not even a fallback pass-through.
    """


class ImageTooLargeError(DocScannerError):
    """Input image exceeds the configured safety ceiling before any
    processing is attempted.

    FATAL by design choice — protects worker memory on resource-constrained
    (mobile / low-RAM / shared multi-tenant) deployments. Rejecting early is
    cheaper than OOM-killing a worker mid-pipeline.
    """


class DocumentDetectionError(DocScannerError):
    """No suitable four-point document contour was found.

    RECOVERABLE — the orchestrator catches this internally and falls back
    to treating the full original frame as the document.
    """


class PerspectiveCorrectionError(DocScannerError):
    """The warp transform could not be computed (e.g. degenerate point
    geometry, zero-area quadrilateral).

    RECOVERABLE — orchestrator falls back to the unwarped original image.
    """


class OCRExtractionError(DocScannerError):
    """Tesseract failed, timed out, or is not installed on this worker.

    RECOVERABLE — the pipeline still returns the corrected image and PDF;
    text output is marked empty with an OCR stage status of FAILED.
    """


class PDFGenerationError(DocScannerError):
    """PDF assembly failed.

    RECOVERABLE only if text extraction already succeeded (caller still
    gets usable text). If both PDF assembly and OCR failed, the job as a
    whole has produced no usable output and is treated as a hard failure.
    """
