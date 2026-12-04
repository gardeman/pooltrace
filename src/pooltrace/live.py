"""Rendering of the live view: the camera view with the calibrated outline, and the top-down view.

Kept free of windows and key handling so it can be tested without a display; the CLI
only shows the returned images.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.warp import top_down

if TYPE_CHECKING:
    from pooltrace.calibration import Calibration
    from pooltrace.types import FloatArray, Image

TOP_DOWN_PX_PER_MM = 0.4
GREEN = (0, 255, 0)
RED = (0, 0, 255)
YELLOW = (0, 255, 255)


def draw_outline(frame: Image, corners: FloatArray, colour: tuple[int, int, int]) -> Image:
    """A copy of the frame with the playfield outline drawn on it."""
    shown = frame.copy()
    polygon = corners.reshape(-1, 1, 2).round().astype(np.int32)
    cv2.polylines(shown, [polygon], isClosed=True, color=colour, thickness=2)
    return shown


def caption(frame: Image, text: str, colour: tuple[int, int, int] = YELLOW) -> Image:
    """A copy of the frame with a line of text in the top-left corner."""
    shown = frame.copy()
    cv2.putText(shown, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
    return shown


def render_live_views(
    frame: Image,
    calibration: Calibration,
    warning: str = "",
    px_per_mm: float = TOP_DOWN_PX_PER_MM,
) -> tuple[Image, Image]:
    """The camera view (outline, optional warning) and the top-down view for one frame."""
    camera_view = draw_outline(frame, calibration.image_corners, GREEN)
    if warning:
        camera_view = caption(camera_view, warning, RED)
    table_mm = (calibration.table.length_mm, calibration.table.width_mm)
    top_down_view = top_down(frame, calibration.image_to_table, table_mm, px_per_mm)
    return camera_view, top_down_view
