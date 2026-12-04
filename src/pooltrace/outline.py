"""Automatic playfield detection (ADR-0004, cloth segmentation).

The cloth is segmented by its dominant hue, the largest cloth region is reduced to a
quadrilateral, and a line is fitted to the contour along each side. On a real table the
cushions are covered in the same cloth, so that outline follows the outer edge of the
cushions. Each side is then moved in to the edge of the bed, found where brightness
drops from the bed into the shadowed cushion face, and neighbouring lines are
intersected to give sub-pixel corners.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from pooltrace.types import FloatArray, Image

HUE_BINS = 180
"""OpenCV stores hue as 0-179."""
HUE_TOLERANCE = 12
MIN_SATURATION = 25
"""Low enough for cloth washed out under the table lamp."""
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
"""Contour points further than this from a candidate side line do not support it."""
CORNER_COUNT = 4
SIDE_BAND_FRACTION = 0.08
"""Contour points within this share of a side's length of its chord are candidates."""
CONSENSUS_TRIALS = 300
BED_SEARCH_FRACTION = 0.15
"""How far inside the cloth outline to look for the bed edge, as a share of the
shorter side of the outline (a cushion is about 5% of the playfield width, and up to
10% of the outline where perspective shows its face)."""
EDGE_SAMPLES = 80
"""Brightness profiles taken across each side."""
EDGE_STEP_PX = 0.5
EDGE_STRIP_PX = 2
"""Profiles are averaged over this many pixels either side, along the edge."""
EDGE_MIN_DROP = 15.0
"""Smallest brightness drop (0-255) from the bed into the cushion that counts as the edge."""
EDGE_INLIER_PX = 2.0
"""Edge points further than this from the fitted line are left out of the final fit."""
MIN_EDGE_POINTS = 10
DARK_BAND_PX = 1.5
"""The dark level is the median within this distance of the darkest sample, not
the noisy minimum itself."""
EDGE_BEYOND_PX = 6.0
"""Profiles run this far past the cloth outline, into the rail."""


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
    """Fit a line (point, direction) to the contour points along one side.

    The rough corners can sit in a pocket or on a ragged patch of mask, so candidate
    points come from a wide band around the chord and the line is found by consensus.
    """
    direction = end - start
    length = float(np.hypot(*direction))
    unit = direction / length
    normal = np.array([-unit[1], unit[0]])
    offsets = contour - start
    along = offsets @ unit / length
    across = np.abs(offsets @ normal)
    band = max(SIDE_DISTANCE_PX, SIDE_BAND_FRACTION * length)
    keep = (along > SIDE_MARGIN) & (along < 1 - SIDE_MARGIN) & (across < band)
    return _consensus_line(contour[keep])


def _consensus_line(points: FloatArray) -> FloatArray | None:
    """The line through the most points (deterministic RANSAC), refined robustly."""
    if len(points) < MIN_EDGE_POINTS:
        return None
    rng = np.random.default_rng(0)
    best: NDArray[np.bool_] | None = None
    for _ in range(CONSENSUS_TRIALS):
        first, second = points[rng.choice(len(points), size=2, replace=False)]
        direction = second - first
        norm = float(np.hypot(*direction))
        if norm == 0:
            continue
        normal = np.array([-direction[1], direction[0]]) / norm
        inliers = np.abs((points - first) @ normal) <= SIDE_DISTANCE_PX
        if best is None or inliers.sum() > best.sum():
            best = inliers
    if best is None:
        return None
    return _robust_line(points[best])


def _edge_offset(profile: FloatArray, search_from: int) -> float | None:
    """Index (sub-sample) of the inner side of the darkest band, or ``None``.

    ``profile`` runs outwards; samples before ``search_from`` are known to be bed. The
    darkest sample past ``search_from`` is the shadowed cushion face (or the rail); the
    edge is where the profile, walking back inwards, crosses halfway between that and
    the bed level, so a sharp step is located without bias. The bed level comes from
    well inside the outline, which ignores the gradual fall-off of lamp light.
    """
    bed = float(np.median(profile[:search_from]))
    index = search_from + int(np.argmin(profile[search_from:]))
    near = round(DARK_BAND_PX / EDGE_STEP_PX)
    darkest = float(np.median(profile[max(search_from, index - near) : index + near + 1]))
    if bed - darkest < EDGE_MIN_DROP:
        return None
    half = (bed + darkest) / 2
    while index > search_from and profile[index - 1] < half:
        index -= 1
    if index == search_from:
        return None
    before, after = float(profile[index - 1]), float(profile[index])
    if before == after:
        return float(index)
    return index - 1 + (before - half) / (before - after)


def _robust_line(points: FloatArray) -> FloatArray | None:
    """Line (vx, vy, x0, y0) through the points, leaving out outliers such as balls."""
    keep = np.ones(len(points), dtype=bool)
    line: FloatArray | None = None
    for threshold in (8.0, 4.0, EDGE_INLIER_PX):
        if keep.sum() < MIN_EDGE_POINTS:
            return None
        fitted = cv2.fitLine(points[keep].astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01)
        line = np.asarray(fitted, dtype=np.float64).reshape(-1)
        normal = np.array([-line[1], line[0]])
        keep = np.abs((points - line[2:]) @ normal) <= threshold
    return line


def _bed_edge(
    grey: NDArray[np.float32], start: FloatArray, end: FloatArray, depth: float
) -> FloatArray | None:
    """Line along the bed edge for the outline side from ``start`` to ``end``.

    The side runs clockwise in image coordinates, so the outward normal points to the
    left of its direction. Each profile starts ``2 * depth`` inside the outline (bed)
    and runs out to just past it.
    """
    direction = (end - start) / float(np.hypot(*(end - start)))
    outward = np.array([direction[1], -direction[0]])
    offsets = np.arange(-2 * depth, EDGE_BEYOND_PX, EDGE_STEP_PX)
    search_from = int(np.searchsorted(offsets, -depth))
    strip = np.arange(-EDGE_STRIP_PX, EDGE_STRIP_PX + 1, dtype=np.float64)
    height, width = grey.shape
    points = []
    for t in np.linspace(SIDE_MARGIN, 1 - SIDE_MARGIN, EDGE_SAMPLES):
        base = start + t * (end - start)
        samples = (
            base[None, None, :]
            + offsets[None, :, None] * outward
            + strip[:, None, None] * direction
        )
        xs, ys = samples[..., 0], samples[..., 1]
        if xs.min() < 0 or ys.min() < 0 or xs.max() > width - 1 or ys.max() > height - 1:
            continue
        values = cv2.remap(grey, xs.astype(np.float32), ys.astype(np.float32), cv2.INTER_LINEAR)
        offset = _edge_offset(np.asarray(values, dtype=np.float64).mean(axis=0), search_from)
        if offset is not None:
            points.append(base + (offsets[0] + offset * EDGE_STEP_PX) * outward)
    if len(points) < MIN_EDGE_POINTS:
        return None
    return _robust_line(np.array(points))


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
    return OutlineDetection(
        corners=_refine_to_bed(frame, corners), confidence=confidence, reason=reason
    )


def _refine_to_bed(frame: Image, outline: FloatArray) -> FloatArray:
    """Move each side of the cloth outline in to the edge of the bed.

    A side whose bed edge cannot be found (no darker cushion face or rail beyond the
    bed) keeps the outline line.
    """
    grey = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    grey_float = np.asarray(grey, dtype=np.float32)
    sides = [(outline[i], outline[(i + 1) % 4]) for i in range(4)]
    depth = BED_SEARCH_FRACTION * min(float(np.hypot(*(end - start))) for start, end in sides)
    lines = []
    for start, end in sides:
        line = _bed_edge(grey_float, start, end, depth)
        if line is None:
            direction = (end - start) / float(np.hypot(*(end - start)))
            line = np.concatenate([direction, start])
        lines.append(line)
    try:
        corners = np.array([_intersect(lines[i - 1], lines[i]) for i in range(4)])
    except np.linalg.LinAlgError:
        return outline
    return order_corners(corners)
