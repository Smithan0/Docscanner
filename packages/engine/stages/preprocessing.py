"""Stage 1: ImagePreprocessor — decode, validate, and prepare a working copy."""

from dataclasses import dataclass

import cv2
import numpy as np

from ..exceptions import ImageTooLargeError, InvalidImageError
from ..models import PipelineConfig


@dataclass
class PreprocessedImage:
    """Container for the downscaled working copy used for detection, plus
    the scale factor needed to map coordinates back to the original
    full-resolution image."""

    original: np.ndarray
    gray: np.ndarray
    edged: np.ndarray
    scale_ratio: float   # original_dim / working_dim ( >= 1.0 )


class ImagePreprocessor:
    """
    Responsibility: decode raw bytes safely, enforce memory ceilings, and
    produce a lightweight working copy for edge/contour detection while
    preserving the full-resolution original for the later warp step.

    Core performance decision: contour detection is expensive and gains
    nothing from full resolution — an edge is an edge whether the frame is
    1000px or 4000px wide. So detection always runs on a downscaled copy;
    only PerspectiveCorrector later touches full resolution. This single
    decision is responsible for most of the engine's mobile/low-resource
    performance headroom (see performance notes in project docs).
    """

    def __init__(self, config: PipelineConfig):
        self.config = config

    def decode(self, image_bytes: bytes) -> np.ndarray:
        """Fatal-failure boundary: rejects unusable input before any
        processing resources are committed."""
        if not image_bytes:
            raise InvalidImageError("Empty image payload.")

        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if image is None:
            raise InvalidImageError(
                "Could not decode image bytes — corrupt file or unsupported format."
            )

        h, w = image.shape[:2]
        if max(h, w) > self.config.max_input_dimension:
            raise ImageTooLargeError(
                f"Image dimension {max(h, w)}px exceeds safety ceiling of "
                f"{self.config.max_input_dimension}px. Reject before further "
                f"processing to protect worker memory."
            )
        return image

    def prepare(self, image: np.ndarray) -> PreprocessedImage:
        h, w = image.shape[:2]
        working_max_dim = self.config.max_working_dimension
        longest_edge = max(h, w)
        scale_ratio = (longest_edge / float(working_max_dim)) if longest_edge > working_max_dim else 1.0

        if scale_ratio > 1.0:
            working = cv2.resize(
                image,
                (int(w / scale_ratio), int(h / scale_ratio)),
                interpolation=cv2.INTER_AREA,
            )
        else:
            working = image

        gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
        k = self.config.blur_kernel_size
        blurred = cv2.GaussianBlur(gray, (k, k), 0)
        edged = cv2.Canny(blurred, self.config.canny_low, self.config.canny_high)
        if self.config.dilate_iterations > 0:
            edged = cv2.dilate(edged, None, iterations=self.config.dilate_iterations)

        # Release intermediate buffers as soon as they're no longer needed —
        # matters when many jobs run concurrently on a memory-capped worker.
        del blurred
        if working is not image:
            del working

        return PreprocessedImage(original=image, gray=gray, edged=edged, scale_ratio=scale_ratio)
