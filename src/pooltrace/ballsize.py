"""Cue-ball diameter measurement in a top-down view, for snapping the table size."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from pooltrace.types import Image

MIN_BRIGHTNESS = 200
MAX_SATURATION = 50
MIN_BALL_PX = 8.0
MAX_ELONGATION = 1.6
"""Largest ratio of the blob's long to short axis still accepted as a ball."""


def cue_ball_diameter_px(top_down_view: Image) -> float | None:
    """Diameter in pixels of the largest white, round blob, or ``None``.

    Uses the short axis of a fitted ellipse, because a ball above the cloth plane is
    stretched away from the camera in a cloth-plane warp.
    """
    hsv = cv2.cvtColor(top_down_view, cv2.COLOR_BGR2HSV)
    _, saturation, value = cv2.split(hsv)
    mask = ((value >= MIN_BRIGHTNESS) & (saturation <= MAX_SATURATION)).astype(np.uint8) * 255
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    candidates: list[float] = []
    for contour in contours:
        if len(contour) < 5:  # noqa: PLR2004 - fitEllipse needs five points
            continue
        (_, _), (axis_a, axis_b), _ = cv2.fitEllipse(contour)
        short, long = sorted((float(axis_a), float(axis_b)))
        if short >= MIN_BALL_PX and long / short <= MAX_ELONGATION:
            candidates.append(short)
    return max(candidates) if candidates else None
