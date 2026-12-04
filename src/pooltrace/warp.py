"""Top-down view of the table from a camera frame."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from pooltrace.types import FloatArray, Image


def top_down_matrix(image_to_table: FloatArray, px_per_mm: float) -> FloatArray:
    """Homography from camera pixels to top-down image pixels."""
    scale = np.diag([px_per_mm, px_per_mm, 1.0])
    return np.asarray(scale @ image_to_table, dtype=np.float64)


def top_down(
    frame: Image,
    image_to_table: FloatArray,
    table_mm: tuple[float, float],
    px_per_mm: float,
) -> Image:
    """Warp a camera frame to a top-down view of the playfield (x right, y down)."""
    length_mm, width_mm = table_mm
    size = (round(length_mm * px_per_mm), round(width_mm * px_per_mm))
    warped = cv2.warpPerspective(frame, top_down_matrix(image_to_table, px_per_mm), size)
    return np.asarray(warped, dtype=np.uint8)
