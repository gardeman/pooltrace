"""Automatic playfield detection (ADR-0004, cloth segmentation).

The cloth is segmented by its dominant hue, the largest cloth region is reduced to a
quadrilateral, and a line is fitted to the contour along each side. Neighbouring lines
are intersected to give sub-pixel corners.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from pooltrace.types import FloatArray, Image

HUE_BINS = 180
"""OpenCV stores hue as 0-179."""
HUE_TOLERANCE = 12
MIN_SATURATION = 60
MIN_VALUE = 40
MIN_AREA_FRACTION = 0.05
"""Smallest share of the image the cloth must cover."""
MIN_FILL_RATIO = 0.9
"""Smallest share of the fitted quadrilateral the cloth region must fill."""
CONFIDENCE_THRESHOLD = 0.8
"""Detections below this confidence go to the manual fallback."""
SIDE_MARGIN = 0.1
"""Share of each side, at both ends, left out of the line fit (corners and pockets)."""
SIDE_DISTANCE_PX = 6.0
"""Contour points further than this from a side's chord are left out of its line fit."""
CORNER_COUNT = 4


@dataclass(frozen=True)
class OutlineDetection:
    """Result of automatic playfield detection."""

    corners: FloatArray | None
    """4x2 image corners in clockwise order starting top-left, or ``None``."""
    confidence: float
    """0 (nothing found) to 1 (clean quadrilateral region)."""
    reason: str
    """Short explanation, shown to the user when confidence is low."""

    @property
    def confident(self) -> bool:
        return self.corners is not None and self.confidence >= CONFIDENCE_THRESHOLD


def _failure(reason: str, confidence: float = 0.0) -> OutlineDetection:
    return OutlineDetection(corners=None, confidence=confidence, reason=reason)


def cloth_mask(frame: Image) -> Image:
    """Binary mask (0 or 255) of pixels with the dominant saturated hue."""
    hsv = np.asarray(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV), dtype=np.uint8)
    hue, saturation, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    saturated = (saturation >= MIN_SATURATION) & (value >= MIN_VALUE)
    if not saturated.any():
        return np.zeros(hue.shape, dtype=np.uint8)
    histogram = np.bincount(hue[saturated].ravel(), minlength=HUE_BINS)
    dominant = int(np.argmax(histogram))
    distance = np.abs(hue.astype(np.int16) - dominant)
    distance = np.minimum(distance, HUE_BINS - distance)
    mask = ((distance <= HUE_TOLERANCE) & saturated).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    return np.asarray(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel), dtype=np.uint8)


def order_corners(points: FloatArray) -> FloatArray:
    """Order four image points clockwise (in image coordinates), starting top-left."""
    centre = points.mean(axis=0)
    angles = np.arctan2(points[:, 1] - centre[1], points[:, 0] - centre[0])
    clockwise = points[np.argsort(angles)]
    start = int(np.argmin(clockwise.sum(axis=1)))
    return np.roll(clockwise, -start, axis=0)


def _quadrilateral(contour: FloatArray) -> FloatArray | None:
    hull = cv2.convexHull(contour.astype(np.float32))
    perimeter = cv2.arcLength(hull, closed=True)
    for fraction in (0.01, 0.02, 0.03, 0.05, 0.08):
        approx = cv2.approxPolyDP(hull, fraction * perimeter, closed=True)
        if len(approx) == CORNER_COUNT:
            return order_corners(np.asarray(approx, dtype=np.float64).reshape(-1, 2))
    return None


def _side_line(contour: FloatArray, start: FloatArray, end: FloatArray) -> FloatArray | None:
    """Fit a line (point, direction) to the contour points along one side."""
    direction = end - start
    length = float(np.hypot(*direction))
    unit = direction / length
    normal = np.array([-unit[1], unit[0]])
    offsets = contour - start
    along = offsets @ unit / length
    across = np.abs(offsets @ normal)
    keep = (along > SIDE_MARGIN) & (along < 1 - SIDE_MARGIN) & (across < SIDE_DISTANCE_PX)
    points = contour[keep]
    if len(points) < 2:  # noqa: PLR2004 - a line needs two points
        return None
    line = cv2.fitLine(points.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01)
    return np.asarray(line, dtype=np.float64).reshape(-1)


def _intersect(first: FloatArray, second: FloatArray) -> FloatArray:
    """Intersection of two lines given as (vx, vy, x0, y0)."""
    d1, p1 = first[:2], first[2:]
    d2, p2 = second[:2], second[2:]
    matrix = np.column_stack([d1, -d2])
    t = np.linalg.solve(matrix, p2 - p1)
    return np.asarray(p1 + t[0] * d1, dtype=np.float64)


def detect_playfield(frame: Image) -> OutlineDetection:
    """Detect the playfield's four corners in a BGR camera frame."""
    mask = cloth_mask(frame)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return _failure("no cloth-coloured region found")
    largest = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(largest))
    image_area = float(mask.shape[0] * mask.shape[1])
    if area / image_area < MIN_AREA_FRACTION:
        return _failure("the cloth region is too small")
    contour = np.asarray(largest, dtype=np.float64).reshape(-1, 2)
    rough = _quadrilateral(contour)
    if rough is None:
        return _failure("the cloth region is not a quadrilateral")
    lines = [_side_line(contour, rough[i], rough[(i + 1) % 4]) for i in range(4)]
    if any(line is None for line in lines):
        return _failure("a cushion edge could not be fitted")
    fitted = [line for line in lines if line is not None]
    try:
        corners = np.array([_intersect(fitted[i - 1], fitted[i]) for i in range(4)])
    except np.linalg.LinAlgError:
        return _failure("two cushion edges are parallel")
    corners = order_corners(corners)
    quad_area = float(cv2.contourArea(corners.astype(np.float32)))
    fill_ratio = area / quad_area if quad_area > 0 else 0.0
    confidence = float(np.clip((fill_ratio - 0.5) / (MIN_FILL_RATIO - 0.5), 0.0, 1.0))
    if fill_ratio > 1 / MIN_FILL_RATIO:
        confidence = 0.0
    reason = "ok" if confidence >= CONFIDENCE_THRESHOLD else "the cloth does not fill the outline"
    return OutlineDetection(corners=corners, confidence=confidence, reason=reason)
