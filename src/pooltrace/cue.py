"""Finding the cue at the cue ball and turning it into an aim (ADR-0007).

The shaft is a thin, pale line pointing at the cue ball. It is searched for along the
rays from the cue ball in a ridge image (a white top-hat), fitted with a robust line
through sub-pixel centre points, and accepted only if its tip is at the ball and the
line passes near the ball centre. The image line and the camera centre span the plane
that contains the cue; the cue is taken to pass through the cue ball centre at an
assumed elevation, which fixes the horizontal aim.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.pose import table_to_image
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from pooltrace.calibration import Calibration
    from pooltrace.types import FloatArray, Image

DEFAULT_ELEVATION_DEG = 10.0
"""Assumed cue elevation; the real clips' shots match 8 to 14 degrees (ADR-0007)."""
COARSE_STEP_DEG = 1.0
"""Angle step of the first search, which samples every second pixel along each ray."""
FINE_STEP_DEG = 0.25
FINE_SPAN_DEG = 1.5
"""The second search covers this angle either side of the first one's best ray."""
SEARCH_START = 1.2
"""Search from this many ball radii from the ball centre (just outside the ball)."""
SEARCH_END = 16.0
"""... to this many ball radii (about 46 cm on the table)."""
TOPHAT_SIZE = 1.2
"""Top-hat kernel diameter in ball radii: about two shaft widths."""
CENTRE_HALF = 0.1
"""Half-width of the strip's centre band, in ball radii."""
SIDE_OFFSET = 0.45
"""Offset of the strip's side bands from its centre, in ball radii."""
MIN_CONTRAST = 8.0
"""Grey levels by which the centre must be brighter than both sides to count as shaft."""
MIN_SHAFT_SHARE = 0.35
MIN_SHAFT_SAMPLES = 40
MAX_TIP_DISTANCE = 6.0
"""The shaft must start within this many ball radii of the ball centre."""
TIP_RUN = 5
"""Consecutive shaft samples that mark where the shaft starts."""
MAX_LINE_OFFSET = 0.6
"""The line must pass within this many ball radii of the ball centre."""
FIT_HALF_WIDTH = 0.5
"""Half-width, in ball radii, of the band across the shaft used for the centre points."""
SMOOTHING_S = 0.5
LOCK_SAMPLES = 3
LOCK_SPREAD_DEG = 0.5
MIN_WINDOW_PX = 3
_TINY = 1e-12


@dataclass(frozen=True)
class CueSighting:
    """A cue found at the cue ball in one frame."""

    aim: FloatArray
    """Unit horizontal aim direction in table coordinates."""
    line_point_px: FloatArray
    """A point on the cue's centreline in the image."""
    line_direction_px: FloatArray
    """Unit direction of the centreline in the image, from the ball towards the butt."""
    tip_px: FloatArray
    """Where the visible shaft starts, next to the ball."""
    end_px: FloatArray
    """Where the visible shaft ends (the bridge hand, an arm, or the search limit)."""
    elevation_deg: float = DEFAULT_ELEVATION_DEG
    """The elevation the aim was computed for."""


def aim_from_line(
    calibration: Calibration,
    point_px: FloatArray,
    direction_px: FloatArray,
    cue_ball_mm: FloatArray,
    elevation_deg: float,
) -> FloatArray | None:
    """Horizontal aim of a cue seen as an image line, for an assumed elevation.

    ``direction_px`` points from the cue ball towards the butt. The cue lies in the plane
    through the camera centre and the image line; among the directions in that plane
    that descend towards the ball at ``elevation_deg``, the one with the butt on the
    shaft's side is returned. ``None`` when no direction in the plane has that elevation.
    """
    pose, intrinsics = calibration.pose, calibration.intrinsics
    undistorted = cv2.undistortPoints(
        np.array([point_px, point_px + 50.0 * direction_px], dtype=np.float64).reshape(-1, 1, 2),
        intrinsics.camera_matrix,
        intrinsics.dist_coeffs,
    ).reshape(-1, 2)
    line = np.cross(np.append(undistorted[0], 1.0), np.append(undistorted[1], 1.0))
    normal = pose.rotation.T @ line
    up = math.copysign(1.0, float(pose.camera_centre[2]))
    horizontal = normal[:2]
    norm = float(np.hypot(*horizontal))
    if norm < _TINY:
        return None
    # The forward axis u = d cos e - up sin e lies in the plane: n.u = 0.
    along_normal = up * float(normal[2]) * math.tan(math.radians(elevation_deg)) / norm
    if abs(along_normal) > 1.0:
        return None
    first = horizontal / norm
    across = np.array([-first[1], first[0]])
    centre_px = table_to_image(cue_ball_mm[None], pose, intrinsics)[0]
    best: tuple[float, FloatArray] | None = None
    for sign in (1.0, -1.0):
        aim = sign * math.sqrt(1.0 - along_normal**2) * across + along_normal * first
        butt = _axis_point(cue_ball_mm, aim, elevation_deg, 300.0, up)
        butt_px = _project(calibration, butt)
        score = float((butt_px - centre_px) @ direction_px)
        if best is None or score > best[0]:
            best = (score, aim)
    assert best is not None  # noqa: S101 - both signs were tried
    return np.asarray(best[1], dtype=np.float64)


def _axis_point(
    ball_mm: FloatArray, aim: FloatArray, elevation_deg: float, back_mm: float, up: float
) -> FloatArray:
    elevation = math.radians(elevation_deg)
    horizontal = ball_mm - back_mm * math.cos(elevation) * aim
    height = BALL_RADIUS_MM + back_mm * math.sin(elevation)
    return np.array([horizontal[0], horizontal[1], up * height], dtype=np.float64)


def _project(calibration: Calibration, point: FloatArray) -> FloatArray:
    projected, _ = cv2.projectPoints(
        point.reshape(1, 3),
        calibration.pose.rvec,
        calibration.pose.tvec,
        calibration.intrinsics.camera_matrix,
        calibration.intrinsics.dist_coeffs,
    )
    return np.asarray(projected, dtype=np.float64).reshape(2)


@dataclass(frozen=True)
class _Window:
    """The part of the frame around the cue ball that is searched."""

    ridge: FloatArray
    origin: FloatArray
    """Top-left corner in frame pixels."""
    centre: FloatArray
    """Ball centre in window pixels."""
    radius: float
    """Ball radius in pixels."""


def _sample(image: FloatArray, points: FloatArray) -> FloatArray:
    """Bilinear samples of ``image`` at an (..., 2) array of window pixels."""
    shape = points.shape[:-1]
    columns = shape[-1] if len(shape) > 1 else 1
    flat = points.reshape(-1, columns, 2).astype(np.float32)
    values = cv2.remap(image, flat[..., 0], flat[..., 1], cv2.INTER_LINEAR, borderValue=0.0)
    return np.asarray(values, dtype=np.float64).reshape(shape)


class CueDetector:
    """Finds the cue pointing at the cue ball in camera frames."""

    def __init__(
        self, calibration: Calibration, elevation_deg: float = DEFAULT_ELEVATION_DEG
    ) -> None:
        self.calibration = calibration
        self.elevation_deg = elevation_deg

    def _window(self, frame: Image, cue_ball_mm: FloatArray) -> _Window | None:
        pose, intrinsics = self.calibration.pose, self.calibration.intrinsics
        centre, edge = table_to_image(
            np.array([cue_ball_mm, cue_ball_mm + np.array([BALL_RADIUS_MM, 0.0])]),
            pose,
            intrinsics,
        )
        radius = float(np.hypot(*(edge - centre)))
        if radius < 1.0:
            return None
        reach = math.ceil(radius * (SEARCH_END + 1.0))
        height, width = frame.shape[:2]
        x0, y0 = max(int(centre[0]) - reach, 0), max(int(centre[1]) - reach, 0)
        x1, y1 = min(int(centre[0]) + reach, width), min(int(centre[1]) + reach, height)
        if min(x1 - x0, y1 - y0) < MIN_WINDOW_PX:
            return None
        grey = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        size = max(3, round(TOPHAT_SIZE * radius) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (size, size))
        ridge = cv2.morphologyEx(grey, cv2.MORPH_TOPHAT, kernel)
        origin = np.array([x0, y0], dtype=np.float64)
        return _Window(np.asarray(ridge, np.float32), origin, centre - origin, radius)

    def detect(self, frame: Image, cue_ball_mm: FloatArray) -> CueSighting | None:
        """The cue at the cue ball (table position ``cue_ball_mm``), if there is one."""
        window = self._window(frame, cue_ball_mm)
        if window is None:
            return None
        found = _search(window)
        if found is None:
            return None
        ray, tip_index = found
        fitted = _fit_line(window, ray)
        if fitted is None:
            return None
        point, direction, end = fitted
        to_centre = window.centre - point
        offset = abs(float(direction[0] * to_centre[1] - direction[1] * to_centre[0]))
        if offset > MAX_LINE_OFFSET * window.radius:
            return None
        aim = aim_from_line(
            self.calibration, point + window.origin, direction, cue_ball_mm, self.elevation_deg
        )
        if aim is None:
            return None
        radii = _radii(window)
        tip = window.centre + radii[tip_index] * ray
        return CueSighting(
            aim=aim,
            line_point_px=point + window.origin,
            line_direction_px=direction,
            tip_px=tip + window.origin,
            end_px=end + window.origin,
            elevation_deg=self.elevation_deg,
        )


def _radii(window: _Window) -> FloatArray:
    radii = np.arange(SEARCH_START * window.radius, SEARCH_END * window.radius, 1.0)
    return np.asarray(radii, dtype=np.float64)


def _shaft_mask(window: _Window, centres: FloatArray, across: FloatArray) -> FloatArray:
    """Whether each sample along strips (``centres``: ... x 2) looks like a shaft."""
    half = max(1.0, CENTRE_HALF * window.radius)
    side = SIDE_OFFSET * window.radius
    offsets = np.linspace(-half, half, 3)
    middle = np.mean(
        [_sample(window.ridge, centres + o * across[..., None, :]) for o in offsets], axis=0
    )
    sides = []
    for sign in (-1.0, 1.0):
        bands = [_sample(window.ridge, centres + sign * (side + d) * across[..., None, :])
                 for d in (0.0, 1.0)]  # fmt: skip
        sides.append(np.mean(bands, axis=0))
    return np.asarray(middle - np.maximum(sides[0], sides[1]) > MIN_CONTRAST)


def _shaft_along(
    window: _Window, angles_deg: FloatArray, radii: FloatArray
) -> tuple[FloatArray, FloatArray]:
    """Rays at the given angles and whether each sample along them looks like shaft."""
    angles = np.radians(angles_deg)
    rays = np.column_stack([np.cos(angles), np.sin(angles)])
    across = np.column_stack([-rays[:, 1], rays[:, 0]])
    centres = window.centre + radii[None, :, None] * rays[:, None, :]
    return rays, _shaft_mask(window, centres, across)


def _search(window: _Window) -> tuple[FloatArray, int] | None:
    """The ray from the ball with the most shaft along it, and where the shaft starts.

    A coarse search over all directions (every second pixel) is refined around its best
    ray at full resolution.
    """
    radii = _radii(window)
    coarse_angles = np.arange(0.0, 360.0, COARSE_STEP_DEG, dtype=np.float64)
    _, coarse = _shaft_along(window, coarse_angles, radii[::2])
    best_coarse = float(np.argmax(coarse.mean(axis=1))) * COARSE_STEP_DEG
    fine_angles = best_coarse + np.arange(
        -FINE_SPAN_DEG, FINE_SPAN_DEG + 1e-9, FINE_STEP_DEG, dtype=np.float64
    )
    rays, shaft = _shaft_along(window, fine_angles, radii)
    share = shaft.mean(axis=1)
    best = int(np.argmax(share))
    if share[best] < MIN_SHAFT_SHARE or shaft[best].sum() < MIN_SHAFT_SAMPLES:
        return None
    runs = np.convolve(shaft[best].astype(np.float64), np.ones(TIP_RUN), mode="valid")
    starts = np.flatnonzero(runs >= TIP_RUN)
    if len(starts) == 0 or radii[starts[0]] > MAX_TIP_DISTANCE * window.radius:
        return None
    return rays[best], int(starts[0])


def _centre_points(window: _Window, ray: FloatArray, origin: FloatArray) -> FloatArray:
    """Sub-pixel shaft centre points across a strip along ``ray`` from ``origin``."""
    across = np.array([-ray[1], ray[0]])
    radii = _radii(window)
    half = FIT_HALF_WIDTH * window.radius
    offsets = np.arange(-half, half + 0.25, 0.5)
    base = origin + radii[:, None] * ray
    profile = _sample(window.ridge, base[:, None, :] + offsets[None, :, None] * across)
    shaft = _shaft_mask(window, base[None], across[None])[0]
    weights = np.clip(profile - np.median(profile, axis=1, keepdims=True), 0.0, None)
    total = weights.sum(axis=1)
    keep = shaft & (total > 0)
    shift = (weights[keep] * offsets).sum(axis=1) / total[keep]
    return np.asarray(base[keep] + shift[:, None] * across, dtype=np.float64)


def _fit_line(window: _Window, ray: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray] | None:
    """Fit the centreline twice: along the ray, then along the first fit."""
    point, direction = window.centre, ray
    points = np.zeros((0, 2))
    for _ in range(2):
        start = point + float((window.centre - point) @ direction) * direction
        points = _centre_points(window, direction, start)
        if len(points) < MIN_SHAFT_SAMPLES:
            return None
        fitted = cv2.fitLine(points.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        line_direction = np.array(fitted[:2], dtype=np.float64)
        if line_direction @ ray < 0:
            line_direction = -line_direction
        point, direction = np.array(fitted[2:], dtype=np.float64), line_direction
    end = points[int(np.argmax((points - window.centre) @ direction))]
    return point, direction, end


@dataclass(frozen=True)
class CueAim:
    """The smoothed aim from recent sightings."""

    aim: FloatArray
    """Unit horizontal aim direction in table coordinates."""
    locked: bool
    """At least ``LOCK_SAMPLES`` recent sightings agree within ``LOCK_SPREAD_DEG``."""
    sighting: CueSighting
    """The latest sighting, for drawing."""
    elevation_deg: float = DEFAULT_ELEVATION_DEG
    """Median elevation of the recent sightings."""


class AimSmoother:
    """Median of the aims seen in the last ``SMOOTHING_S`` seconds, and the locked state."""

    def __init__(self, window_s: float = SMOOTHING_S) -> None:
        self.window_s = window_s
        self._recent: deque[tuple[float, float, float]] = deque()
        self._latest: CueSighting | None = None

    def reset(self) -> None:
        self._recent.clear()
        self._latest = None

    def update(self, sighting: CueSighting | None, timestamp: float) -> CueAim | None:
        """Add this frame's sighting (or none); return the smoothed aim, if any is recent."""
        while self._recent and self._recent[0][0] < timestamp - self.window_s:
            self._recent.popleft()
        if sighting is not None:
            angle = math.atan2(sighting.aim[1], sighting.aim[0])
            self._recent.append((timestamp, angle, sighting.elevation_deg))
            self._latest = sighting
        if not self._recent or self._latest is None:
            return None
        latest = self._recent[-1][1]
        # Unwrap around the latest angle so the median does not straddle ±180°.
        angles = np.array([latest + _wrap(angle - latest) for _, angle, _ in self._recent])
        elevation = float(np.median([e for _, _, e in self._recent]))
        median = float(np.median(angles))
        spread = float(np.max(np.abs(angles - median)))
        locked = len(angles) >= LOCK_SAMPLES and math.degrees(spread) <= LOCK_SPREAD_DEG
        aim = np.array([math.cos(median), math.sin(median)])
        return CueAim(aim=aim, locked=locked, sighting=self._latest, elevation_deg=elevation)


def _wrap(angle: float) -> float:
    return (angle + math.pi) % (2 * math.pi) - math.pi
