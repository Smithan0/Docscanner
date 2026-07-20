"""Stage 5: PDFGenerator — assemble the corrected image into a PDF byte stream."""

import cv2
import numpy as np
import img2pdf

from ..exceptions import PDFGenerationError
from ..models import PipelineConfig


class PDFGenerator:
    """
    Responsibility: assemble the corrected image into a PDF byte stream.

    img2pdf is chosen over reportlab for this image-to-PDF path
    specifically: it embeds an already-encoded JPEG directly into a PDF
    container without re-rasterizing or re-encoding, which is both faster
    and lighter on memory — relevant when a single worker may be
    assembling many PDFs concurrently.
    """

    def __init__(self, config: PipelineConfig):
        self.config = config

    def generate(self, image: np.ndarray) -> bytes:
        try:
            success, buffer = cv2.imencode(
                ".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, self.config.pdf_jpeg_quality]
            )
            if not success:
                raise PDFGenerationError(
                    "Failed to encode corrected image as JPEG prior to PDF assembly."
                )
            return img2pdf.convert(buffer.tobytes())
        except PDFGenerationError:
            raise
        except Exception as e:
            raise PDFGenerationError(f"PDF assembly failed: {e}") from e
