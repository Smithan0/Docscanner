"""Stage 3: PerspectiveCorrector — warp the full-resolution image to a flat, top-down view."""

import cv2
import numpy as np

from ..exceptions import PerspectiveCorrectionError
from ..models import PipelineConfig


class PerspectiveCorrector:
    """
    Responsibility: given the ORIGINAL full-resolution image and four
    ordered corner points, compute and apply a perspective transform to
    produce a flat, rectified view of the document.

    This is the one stage where resolution matters — it directly
    determines OCR input quality downstream, so it deliberately never
    touches the downscaled working copy used for detection.
    """

    def __init__(self, config: PipelineConfig):
        self.config = config

    def warp(self, image: np.ndarray, points: np.ndarray) -> np.ndarray:
        try:
            (tl, tr, br, bl) = points

            width_a = np.linalg.norm(br - bl)
            width_b = np.linalg.norm(tr - tl)
            max_width = max(int(width_a), int(width_b))

            height_a = np.linalg.norm(tr - br)
            height_b = np.linalg.norm(tl - bl)
            max_height = max(int(height_a), int(height_b))

            if max_width < 10 or max_height < 10:
                raise PerspectiveCorrectionError(
                    "Degenerate geometry — computed output dimensions too small to be a real document."
                )

            dst = np.array(
                [[0, 0], [max_width - 1, 0], [max_width - 1, max_height - 1], [0, max_height - 1]],
                dtype=np.float32,
            )
            matrix = cv2.getPerspectiveTransform(points, dst)
            warped = cv2.warpPerspective(image, matrix, (max_width, max_height))
            return warped
        except cv2.error as e:
            raise PerspectiveCorrectionError(f"OpenCV warp failed: {e}") from e

    def enhance_scan_look(self, warped: np.ndarray) -> np.ndarray:
        """Optional post-warp cleanup: converts to a clean black-and-white
        'scanned document' look via adaptive thresholding. Improves OCR
        accuracy under uneven lighting/shadow, which is the norm for
        phone-camera captures rather than the exception.

        Tradeoff: this discards color information. Controlled by
        `PipelineConfig.apply_adaptive_threshold` so callers who need a
        color-preserved PDF (e.g. scanning a photo, not a text document)
        can disable it.
        """
        gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY)
        thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 25, 15
        )
        return thresh
