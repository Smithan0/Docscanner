"""
Data contracts shared across pipeline stages.

Keeping these as plain dataclasses (no framework types, no ORM, no pydantic
dependency) is deliberate: this package must be importable from a Flask
worker, a FastAPI worker, a Celery task, or a bare CLI script with zero
framework coupling.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List, Dict
import numpy as np


class StageStatus(str, Enum):
    SUCCESS = "success"     # stage completed as intended
    FALLBACK = "fallback"   # stage degraded but pipeline continued with a substitute result
    FAILED = "failed"       # stage produced no usable output
    SKIPPED = "skipped"     # stage was not attempted (upstream short-circuit)


@dataclass
class PipelineConfig:
    """All tunables live here so behavior can be adjusted per-deployment
    (e.g. a lighter-weight profile for mobile/low-resource workers) without
    touching stage logic."""

    # -- Preprocessing / detection resolution control --
    max_working_dimension: int = 1000     # downscale ceiling used for edge/contour detection
    max_input_dimension: int = 4000       # hard reject ceiling for raw input (memory guard)
    blur_kernel_size: int = 5
    canny_low: int = 50
    canny_high: int = 150
    dilate_iterations: int = 1

    # -- Detection tuning --
    min_contour_area_ratio: float = 0.2       # contour must cover >=20% of working frame to count
    approx_poly_epsilon_ratio: float = 0.02

    # -- Perspective correction --
    apply_adaptive_threshold: bool = True     # "scanned look" cleanup post-warp; also aids OCR

    # -- OCR --
    ocr_lang: str = "eng"
    ocr_psm: int = 6                          # assume a uniform block of text
    ocr_timeout_seconds: int = 15
    ocr_min_confidence: float = 40.0          # below this, OCR stage is marked FALLBACK, not FAILED

    # -- PDF --
    pdf_jpeg_quality: int = 85

    # -- Fallback behavior switches --
    allow_detection_fallback: bool = True
    allow_ocr_fallback: bool = True


@dataclass
class DetectionResult:
    points: Optional[np.ndarray]   # 4x2 float32 array of document corners (full-res coords), or None
    status: StageStatus
    method: str                    # "contour" | "fallback_full_frame"
    confidence: float = 0.0


@dataclass
class OCRResult:
    text: str
    confidence: float
    status: StageStatus
    word_count: int = 0


@dataclass
class ProcessingResult:
    """The single object returned to every caller of the engine, regardless
    of how many stages degraded or failed along the way."""

    success: bool
    corrected_image: Optional[np.ndarray]
    extracted_text: str
    ocr_confidence: float
    pdf_bytes: Optional[bytes]
    stage_statuses: Dict[str, StageStatus] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    timings_ms: Dict[str, float] = field(default_factory=dict)
