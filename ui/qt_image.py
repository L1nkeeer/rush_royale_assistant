"""
numpy -> QImage conversion shared by the preview, calibration and labeling views.

PyQt6 6.11 accepts a memoryview only while its buffer is C-contiguous.  A board
ROI slice (``frame[y0:y1, x0:x1]``) or any other strided view hands a
non-contiguous memoryview to ``ndarray.data``, and QImage then fails with
"argument 1 has unexpected type 'memoryview'".  The previous inline calls passed
``.data`` straight through, so every preview tick raised TypeError as soon as the
frame reached the widget as a view instead of a fresh capture buffer.
"""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np
from PyQt6.QtGui import QImage

_BGR888 = getattr(QImage.Format, "Format_BGR888", None)


def bgr_to_qimage(frame: Optional[np.ndarray]) -> Optional[QImage]:
    """
    Converts a uint8 BGR array into a QImage that owns its pixels.

    Returns None for missing, empty or non-3-channel input so callers can skip
    the repaint instead of crashing.  ``.copy()`` detaches the image from the
    numpy buffer, which keeps the caller free to drop the array reference
    (a borrowed buffer would be freed while Qt still points at it).
    """
    if frame is None or frame.size == 0 or frame.ndim != 3 or frame.shape[2] != 3:
        return None

    if not frame.flags["C_CONTIGUOUS"]:
        frame = np.ascontiguousarray(frame)

    h, w = frame.shape[:2]
    if _BGR888 is not None:
        image = QImage(frame.data, w, h, frame.strides[0], _BGR888)
    else:
        # Older Qt builds have no BGR888 format; pay for the channel swap.
        rgb = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888)

    if image.isNull():
        return None
    return image.copy()
