"""
Shared synthetic-image fixtures used across engine, security, and
integration tests. Moved out of smoke_test.py during the apps/+packages/
restructuring so both tests/engine and tests/integration can import the
same helpers without one test file importing another.
"""
import cv2
import numpy as np


def make_synthetic_document_photo() -> bytes:
    """Builds a fake 'photo' of a white page with text, sitting at a
    slight perspective skew on a dark background — mimics a phone photo
    of a document on a desk."""
    canvas = np.full((900, 1200, 3), 40, dtype=np.uint8)  # dark background/desk

    page_pts = np.array([[250, 150], [950, 100], [1000, 800], [200, 820]], dtype=np.int32)
    cv2.fillConvexPoly(canvas, page_pts, (255, 255, 255))

    for i, line in enumerate(["DOCSCANNER TEST PAGE", "INVOICE NO. 4471", "TOTAL DUE: 128.50"]):
        cv2.putText(
            canvas, line, (320, 300 + i * 80), cv2.FONT_HERSHEY_SIMPLEX,
            1.1, (0, 0, 0), 2, cv2.LINE_AA,
        )

    ok, buf = cv2.imencode(".jpg", canvas)
    assert ok
    return buf.tobytes()


def make_blank_noise_image() -> bytes:
    """No document-like quadrilateral present at all — should trigger
    the detection fallback path."""
    noise = np.random.randint(0, 255, (600, 800, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", noise)
    assert ok
    return buf.tobytes()
