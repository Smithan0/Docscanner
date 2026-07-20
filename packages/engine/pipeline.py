"""DocumentScannerEngine — the single entry point external callers should import."""

import logging
import time
from typing import Optional

from .exceptions import (
    ImageTooLargeError,
    InvalidImageError,
    OCRExtractionError,
    PerspectiveCorrectionError,
)
from .models import PipelineConfig, ProcessingResult, StageStatus
from .stages.boundary_detection import DocumentDetector
from .stages.ocr import OCRExtractor
from .stages.pdf_export import PDFGenerator
from .stages.perspective_correction import PerspectiveCorrector
from .stages.preprocessing import ImagePreprocessor

logger = logging.getLogger("docscanner.engine")


class DocumentScannerEngine:
    """
    Facade / orchestrator for the full pipeline:

        bytes -> decode -> preprocess -> detect -> warp -> OCR -> PDF -> ProcessingResult

    This is the ONLY class external callers (API workers, CLI tools, batch
    jobs, notebooks) should import. It is entirely framework-agnostic — no
    HTTP, no queue, no database code lives here or anywhere in this
    package. That boundary is what lets the exact same engine run inside a
    Celery worker, an AWS Lambda, or a bare CLI script without
    modification — only the caller changes.

    Failure philosophy:
        - A FATAL condition (undecodable input, input over the memory-safety
          ceiling) raises nothing to the caller — it is caught here and
          returned as a `ProcessingResult(success=False, ...)` with the
          reason in `errors`. The engine never raises out of `process()`.
        - Every other stage failure is RECOVERABLE: it is caught, logged
          into `stage_statuses` / `warnings`, and the pipeline continues
          with a sensible fallback so the caller gets the best available
          partial result rather than nothing at all.
    """

    def __init__(self, config: Optional[PipelineConfig] = None):
        self.config = config or PipelineConfig()
        self.preprocessor = ImagePreprocessor(self.config)
        self.detector = DocumentDetector(self.config)
        self.corrector = PerspectiveCorrector(self.config)
        self.ocr_extractor = OCRExtractor(self.config)
        self.pdf_generator = PDFGenerator(self.config)

    def process(self, image_bytes: bytes) -> ProcessingResult:
        stage_statuses: dict = {}
        warnings: list = []
        errors: list = []
        timings: dict = {}

        # ---- Stage 0: decode + validate (FATAL if it fails) ----
        t0 = time.perf_counter()
        try:
            original = self.preprocessor.decode(image_bytes)
        except (InvalidImageError, ImageTooLargeError) as e:
            logger.warning("Fatal decode failure: %s", e)
            return ProcessingResult(
                success=False,
                corrected_image=None,
                extracted_text="",
                ocr_confidence=0.0,
                pdf_bytes=None,
                stage_statuses={"decode": StageStatus.FAILED},
                errors=[str(e)],
            )
        timings["decode_ms"] = (time.perf_counter() - t0) * 1000
        stage_statuses["decode"] = StageStatus.SUCCESS

        # ---- Stage 1: preprocessing ----
        t0 = time.perf_counter()
        prep = self.preprocessor.prepare(original)
        timings["preprocess_ms"] = (time.perf_counter() - t0) * 1000
        stage_statuses["preprocess"] = StageStatus.SUCCESS

        # ---- Stage 2: document detection (RECOVERABLE) ----
        t0 = time.perf_counter()
        detection = self.detector.detect(prep)
        if detection.status != StageStatus.SUCCESS:
            if self.config.allow_detection_fallback:
                warnings.append("Document edges not found — falling back to full-frame capture.")
                detection = self.detector.fallback_full_frame(original)
            else:
                errors.append("Document detection failed and fallback is disabled.")
                return ProcessingResult(
                    success=False,
                    corrected_image=None,
                    extracted_text="",
                    ocr_confidence=0.0,
                    pdf_bytes=None,
                    stage_statuses={**stage_statuses, "detect": StageStatus.FAILED},
                    warnings=warnings,
                    errors=errors,
                    timings_ms=timings,
                )
        timings["detect_ms"] = (time.perf_counter() - t0) * 1000
        stage_statuses["detect"] = detection.status

        # ---- Stage 3: perspective correction (RECOVERABLE) ----
        t0 = time.perf_counter()
        try:
            corrected = self.corrector.warp(original, detection.points)
            if self.config.apply_adaptive_threshold:
                corrected = self.corrector.enhance_scan_look(corrected)
            stage_statuses["perspective"] = StageStatus.SUCCESS
        except PerspectiveCorrectionError as e:
            warnings.append(f"Perspective correction failed, falling back to original image: {e}")
            corrected = original
            stage_statuses["perspective"] = StageStatus.FALLBACK
        timings["perspective_ms"] = (time.perf_counter() - t0) * 1000

        # ---- Stage 4: OCR (RECOVERABLE) ----
        t0 = time.perf_counter()
        extracted_text = ""
        ocr_confidence = 0.0
        try:
            ocr_result = self.ocr_extractor.extract(corrected)
            extracted_text = ocr_result.text
            ocr_confidence = ocr_result.confidence
            stage_statuses["ocr"] = ocr_result.status
            if ocr_result.status == StageStatus.FALLBACK:
                warnings.append("OCR produced low-confidence or empty output.")
        except OCRExtractionError as e:
            stage_statuses["ocr"] = StageStatus.FAILED
            if self.config.allow_ocr_fallback:
                warnings.append(f"OCR failed — continuing with empty text: {e}")
            else:
                errors.append(str(e))
                return ProcessingResult(
                    success=False,
                    corrected_image=corrected,
                    extracted_text="",
                    ocr_confidence=0.0,
                    pdf_bytes=None,
                    stage_statuses=stage_statuses,
                    warnings=warnings,
                    errors=errors,
                    timings_ms=timings,
                )
        timings["ocr_ms"] = (time.perf_counter() - t0) * 1000

        # ---- Stage 5: PDF generation (fatal ONLY if text extraction also failed) ----
        t0 = time.perf_counter()
        pdf_bytes = None
        try:
            pdf_bytes = self.pdf_generator.generate(corrected)
            stage_statuses["pdf"] = StageStatus.SUCCESS
        except Exception as e:  # noqa: BLE001 - PDFGenerationError plus any encode edge case
            stage_statuses["pdf"] = StageStatus.FAILED
            if not extracted_text:
                errors.append(f"PDF generation failed and no text was extracted: {e}")
                return ProcessingResult(
                    success=False,
                    corrected_image=corrected,
                    extracted_text=extracted_text,
                    ocr_confidence=ocr_confidence,
                    pdf_bytes=None,
                    stage_statuses=stage_statuses,
                    warnings=warnings,
                    errors=errors,
                    timings_ms=timings,
                )
            warnings.append(f"PDF generation failed, but extracted text is still available: {e}")
        timings["pdf_ms"] = (time.perf_counter() - t0) * 1000

        overall_success = pdf_bytes is not None or bool(extracted_text)

        return ProcessingResult(
            success=overall_success,
            corrected_image=corrected,
            extracted_text=extracted_text,
            ocr_confidence=ocr_confidence,
            pdf_bytes=pdf_bytes,
            stage_statuses=stage_statuses,
            warnings=warnings,
            errors=errors,
            timings_ms=timings,
        )
