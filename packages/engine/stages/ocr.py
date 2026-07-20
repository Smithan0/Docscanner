"""Stage 4: OCRExtractor — run Tesseract against the corrected image."""

import numpy as np
import pytesseract
from pytesseract import TesseractError, TesseractNotFoundError

from ..exceptions import OCRExtractionError
from ..models import OCRResult, PipelineConfig, StageStatus


class OCRExtractor:
    """
    Responsibility: run OCR against the corrected image and return
    extracted text plus a confidence estimate.

    Deliberately isolated behind this single class so Tesseract can be
    swapped for a cloud OCR API (Textract, Google Vision) later without
    touching any other stage — the contract is just
    `extract(image) -> OCRResult`.
    """

    def __init__(self, config: PipelineConfig):
        self.config = config

    def extract(self, image: np.ndarray) -> OCRResult:
        try:
            tess_config = f"--psm {self.config.ocr_psm}"
            data = pytesseract.image_to_data(
                image,
                lang=self.config.ocr_lang,
                config=tess_config,
                timeout=self.config.ocr_timeout_seconds,
                output_type=pytesseract.Output.DICT,
            )
        except TesseractNotFoundError as e:
            raise OCRExtractionError(
                "Tesseract binary not found on this worker — check deployment image / PATH."
            ) from e
        except RuntimeError as e:
            # pytesseract raises RuntimeError specifically on subprocess timeout.
            raise OCRExtractionError(
                f"OCR timed out after {self.config.ocr_timeout_seconds}s: {e}"
            ) from e
        except TesseractError as e:
            raise OCRExtractionError(f"Tesseract execution error: {e}") from e

        words, confidences = [], []
        for word, conf in zip(data.get("text", []), data.get("conf", [])):
            word = word.strip()
            if not word:
                continue
            try:
                conf_val = float(conf)
            except (TypeError, ValueError):
                continue
            if conf_val < 0:  # tesseract emits -1 for non-text regions
                continue
            words.append(word)
            confidences.append(conf_val)

        text = " ".join(words)
        avg_confidence = (sum(confidences) / len(confidences)) if confidences else 0.0

        # Low confidence or empty output is not an exception — it's a
        # legitimate, common outcome (blurry photo, handwriting, sparse
        # page) and is reported as a degraded status, not a failure.
        status = StageStatus.SUCCESS
        if not words or avg_confidence < self.config.ocr_min_confidence:
            status = StageStatus.FALLBACK

        return OCRResult(text=text, confidence=avg_confidence, status=status, word_count=len(words))
