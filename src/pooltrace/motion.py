"""Motion streaks in the ball-plane view, against the settled table (ADR-0008).

A ball rolling at several metres per second is blurred into a streak that the ball
detector cannot fit. Differencing the view against the view of the last settled table
still shows it: the streak's centroid is the ball's mid-exposure position. Blobs are
kept only if they are about one ball wide (a cue is thinner, an arm or a hand wider),
not too long for one frame's travel, and not on a ball's settled spot, where a ball
that has left shows as a ball-sized patch of cloth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.balls import Ball
from pooltrace.table import BALL_DIAMETER_MM

if TYPE_CHECKING:
    from collections.abc import Sequence

    from numpy.typing import NDArray

    from pooltrace.types import FloatArray, Image

DIFFERENCE = 30
"""Grey-level difference from the settled view that counts as change."""
MIN_WIDTH = 0.6 * BALL_DIAMETER_MM
MAX_WIDTH = 1.6 * BALL_DIAMETER_MM
MAX_LENGTH = 6.0 * BALL_DIAMETER_MM
MIN_AREA = 0.3 * np.pi * (BALL_DIAMETER_MM / 2) ** 2
SPOT_MM = 0.8 * BALL_DIAMETER_MM
"""Blobs centred this close to a settled ball's spot are that spot (the ball has left)."""


MIN_MERGED = 2
"""Detections on one blurred streak that are taken to be the same ball."""
BLUR_LENGTH = 1.4 * BALL_DIAMETER_MM
"""A streak at least this long is one blurred, moving ball."""


@dataclass(frozen=True)
class Streak:
    """A ball-like motion blob (table millimetres)."""

    centre_mm: FloatArray
    """Centroid: a moving ball's mid-exposure position."""
    axis: FloatArray
    """Unit direction of the blob's long side."""
    length_mm: float
    width_mm: float

    @property
    def blurred(self) -> bool:
        """Whether the blob is one ball smeared along its motion."""
        return self.length_mm >= BLUR_LENGTH

    def covers(self, point_mm: FloatArray) -> bool:
        """Whether a point lies on the streak (within half a ball of its outline)."""
        offset = point_mm - self.centre_mm
        along = abs(float(offset @ self.axis))
        across = abs(float(offset[0] * self.axis[1] - offset[1] * self.axis[0]))
        return along <= self.length_mm / 2 and across <= self.width_mm / 2 + BALL_DIAMETER_MM / 4


class StreakFinder:
    """Finds ball-sized motion blobs against a background view of the settled table."""

    def __init__(self, px_per_mm: float, off_bed: NDArray[np.bool_]) -> None:
        self.px_per_mm = px_per_mm
        self._on_bed = (~off_bed).astype(np.uint8)
        self._background: NDArray[np.uint8] | None = None
        self._spots: FloatArray = np.zeros((0, 2))

    def set_background(self, view: Image, settled_mm: Sequence[FloatArray]) -> None:
        """Remember the view and the ball positions of a settled table."""
        self._background = _grey(view)
        self._spots = np.array(settled_mm, dtype=np.float64).reshape(-1, 2)

    def streaks(self, view: Image) -> list[Streak]:
        """Ball-like motion blobs in the view."""
        if self._background is None:
            return []
        different = (cv2.absdiff(_grey(view), self._background) > DIFFERENCE).astype(np.uint8)
        changed = cv2.morphologyEx(
            different * self._on_bed, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)
        )
        count, labels, stats, centroids = cv2.connectedComponentsWithStats(changed)
        found = []
        for index in range(1, count):
            area_mm2 = stats[index, cv2.CC_STAT_AREA] / self.px_per_mm**2
            if area_mm2 < MIN_AREA:
                continue
            x, y, w, h = (int(v) for v in stats[index, :4])
            box = labels[y : y + h, x : x + w] == index
            points = (np.argwhere(box)[:, ::-1] + np.array([x, y])).astype(np.float32)
            (_, _), (side_a, side_b), angle = cv2.minAreaRect(points)
            width, length = sorted((side_a / self.px_per_mm, side_b / self.px_per_mm))
            if not (MIN_WIDTH <= width <= MAX_WIDTH and length <= MAX_LENGTH):
                continue
            centre = np.asarray(centroids[index] / self.px_per_mm, dtype=np.float64)
            if len(self._spots) and float(np.min(np.hypot(*(self._spots - centre).T))) < SPOT_MM:
                continue
            radians = np.radians(angle if side_a >= side_b else angle + 90.0)
            axis = np.array([np.cos(radians), np.sin(radians)])
            found.append(Streak(centre, axis, length, width))
        return found


def merge_blurred(balls: Sequence[Ball], streaks: Sequence[Streak]) -> list[Ball]:
    """Replace two or more detections on one blurred streak by one ball at its centroid.

    The detector often fits a blurred ball twice, once near each end of its streak; the
    streak's centroid is the ball's position at mid-exposure. A single detection on a
    streak is left alone: the streak may be the cue or a hand moving behind the ball.
    """
    merged = list(balls)
    for streak in streaks:
        if not streak.blurred:
            continue
        on = [ball for ball in merged if streak.covers(ball.position_mm)]
        if len(on) < MIN_MERGED:
            continue
        merged = [ball for ball in merged if not any(ball is other for other in on)]
        merged.append(
            Ball(
                position_mm=streak.centre_mm,
                is_cue=any(ball.is_cue for ball in on),
                fill=max(ball.fill for ball in on),
                ring_cloth=max(ball.ring_cloth for ball in on),
            )
        )
    return merged


def _grey(view: Image) -> NDArray[np.uint8]:
    grey = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    return np.asarray(cv2.GaussianBlur(grey, (5, 5), 0), dtype=np.uint8)
