"""Stage 2: DocumentDetector — locate the document's four corner points."""

import cv2
import numpy as np

from ..models import DetectionResult, PipelineConfig, StageStatus
from .preprocessing import PreprocessedImage


class DocumentDetector:
    """
    Responsibility: find the document boundary within the downscaled
    working frame using classical contour analysis (no ML model — a
    deliberate choice; see tradeoffs doc for when to revisit this).

    Detection runs entirely on `prep.edged` (the small working frame).
    Found points are scaled back up to full-resolution coordinates before
    being handed to PerspectiveCorrector, so the expensive search never
    touches the full-size image.
    """

    def __init__(self, config: PipelineConfig):
        self.config = config

    def detect(self, prep: PreprocessedImage) -> DetectionResult:
        contours, _ = cv2.findContours(prep.edged.copy(), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return DetectionResult(points=None, status=StageStatus.FAILED, method="contour")

        working_area = prep.edged.shape[0] * prep.edged.shape[1]
        # Only the 5 largest contours are plausible document-boundary candidates;
        # sorting the full contour list would waste cycles on background noise.
        candidates = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

        for c in candidates:
            area = cv2.contourArea(c)
            if area < self.config.min_contour_area_ratio * working_area:
                continue  # too small to plausibly be "the document"

            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, self.config.approx_poly_epsilon_ratio * peri, True)

            if len(approx) == 4:
                points = approx.reshape(4, 2).astype(np.float32)
                scaled_points = points * prep.scale_ratio  # map back to full-res coordinates
                return DetectionResult(
                    points=self._order_points(scaled_points),
                    status=StageStatus.SUCCESS,
                    method="contour",
                    confidence=float(area / working_area),
                )

        return DetectionResult(points=None, status=StageStatus.FAILED, method="contour")

    @staticmethod
    def _order_points(pts: np.ndarray) -> np.ndarray:
        """Order 4 points as top-left, top-right, bottom-right, bottom-left.

        Contour point order from OpenCV is arbitrary; the warp transform
        needs a consistent corner-to-corner mapping or the output will be
        mirrored or rotated incorrectly.
        """
        rect = np.zeros((4, 2), dtype=np.float32)
        s = pts.sum(axis=1)
        rect[0] = pts[np.argmin(s)]      # top-left     -> smallest sum
        rect[2] = pts[np.argmax(s)]      # bottom-right -> largest sum
        diff = np.diff(pts, axis=1)
        rect[1] = pts[np.argmin(diff)]   # top-right    -> smallest difference
        rect[3] = pts[np.argmax(diff)]   # bottom-left  -> largest difference
        return rect

    def fallback_full_frame(self, original_image: np.ndarray) -> DetectionResult:
        """Used by the orchestrator when contour detection fails and
        `config.allow_detection_fallback` is True. Treats the entire
        original frame as "the document" rather than aborting the job —
        the caller still gets a usable (if uncropped) PDF and OCR pass."""
        h, w = original_image.shape[:2]
        points = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
        return DetectionResult(
            points=points, status=StageStatus.FALLBACK, method="fallback_full_frame", confidence=0.0
        )
