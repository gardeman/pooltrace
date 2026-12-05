"""The screen overlay: a shot prediction drawn on the camera and top-down views (ADR-0006).

Paths are ball-centre polylines in table millimetres. In the camera view they are drawn
at ball-centre height, sampled densely so that lens distortion bends them like the
balls' real paths; in the top-down view they are scaled to pixels.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.physics import EventKind, pocket_positions
from pooltrace.pose import table_to_image
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Callable

    from pooltrace.calibration import Calibration
    from pooltrace.physics import Event, ShotPrediction
    from pooltrace.table import TableSize
    from pooltrace.types import FloatArray, Image

    Projection = Callable[[FloatArray, float], FloatArray]
    """Table points (mm) at a height above the cloth (mm) to view pixels."""

CUE_PATH_COLOUR = (255, 255, 255)
OBJECT_PATH_COLOUR = (255, 255, 0)
POT_COLOUR = (128, 255, 128)
"""Lighter than the playfield outline's green."""
MISS_COLOUR = (0, 0, 255)
UNCERTAIN_COLOUR = (0, 165, 255)
AIM_COLOUR = (0, 255, 255)
CUE_LINE_COLOUR = (0, 255, 255)
DIM = 0.45
"""Opacity of a prediction from a cue aim that is not locked yet."""
UNCERTAIN_BELOW = 0.75
"""Events with a lower confidence are drawn in ``UNCERTAIN_COLOUR``."""
SAMPLE_MM = 20.0
POCKET_MARK_MM = 45.0
MARK_MM = 12.0


@dataclass(frozen=True)
class ShotOverlay:
    """Everything the screen overlay draws for one frame."""

    text: str
    """The summary line."""
    prediction: ShotPrediction | None = None
    aim_mm: FloatArray | None = None
    """The mouse aim point, if it is the aim in use or no aim is."""
    cue_line_px: tuple[FloatArray, FloatArray] | None = None
    """The detected shaft (tip and far end) in camera pixels."""
    dimmed: bool = False
    """Draw the prediction faintly: the cue's aim is not locked yet."""


def _densify(points: FloatArray, step_mm: float = SAMPLE_MM) -> FloatArray:
    """The polyline with extra points at most ``step_mm`` apart."""
    out = [points[:1]]
    for start, end in itertools.pairwise(points):
        count = max(1, int(np.ceil(float(np.hypot(*(end - start))) / step_mm)))
        fractions = np.linspace(0.0, 1.0, count + 1)[1:, None]
        out.append(start + fractions * (end - start))
    return np.vstack(out)


def _circle(centre: FloatArray, radius_mm: float, count: int = 36) -> FloatArray:
    angles = np.linspace(0.0, 2 * np.pi, count, endpoint=False)
    return np.asarray(
        centre + radius_mm * np.column_stack([np.cos(angles), np.sin(angles)]), dtype=np.float64
    )


def _pixels(points: FloatArray) -> np.ndarray:
    return np.asarray(points.round().astype(np.int32).reshape(-1, 1, 2))


def _polyline(view: Image, points: FloatArray, colour: tuple[int, int, int], *, closed: bool,
              thickness: int = 2) -> None:  # fmt: skip
    cv2.polylines(view, [_pixels(points)], isClosed=closed, color=colour, thickness=thickness,
                  lineType=cv2.LINE_AA)  # fmt: skip


def _event_colour(event: Event, normal: tuple[int, int, int]) -> tuple[int, int, int]:
    return UNCERTAIN_COLOUR if event.confidence < UNCERTAIN_BELOW else normal


def draw_prediction(
    view: Image, prediction: ShotPrediction, table: TableSize, project: Projection
) -> Image:
    """A copy of the view with the prediction's paths, ghost balls, pots and misses.

    The cue ball's path is white and object balls' paths cyan; a thin ring marks each
    contact's ghost ball, a thick ring where a ball stops (physical model), a disc a pot
    (green) and a cross a miss (red). Events that do
    not survive aim errors of a degree are orange.
    """
    shown = view.copy()
    cue_balls = {path.ball for path in prediction.paths if path.is_cue}
    for path in prediction.paths:
        colour = CUE_PATH_COLOUR if path.is_cue else OBJECT_PATH_COLOUR
        _polyline(shown, project(_densify(path.points_mm), BALL_RADIUS_MM), colour, closed=False)
    pockets = pocket_positions(table)
    for event in prediction.events:
        colour = CUE_PATH_COLOUR if event.ball in cue_balls else OBJECT_PATH_COLOUR
        if event.kind is EventKind.CONTACT:  # the ghost ball
            ring = project(_circle(event.position_mm, BALL_RADIUS_MM), BALL_RADIUS_MM)
            _polyline(shown, ring, _event_colour(event, colour), closed=True, thickness=1)
        elif event.kind is EventKind.POCKET and event.other is not None:
            mark = project(_circle(pockets[event.other], POCKET_MARK_MM), 0.0)
            cv2.fillPoly(shown, [_pixels(mark)], _event_colour(event, POT_COLOUR), cv2.LINE_AA)
        elif event.kind is EventKind.MISS:
            corners = event.position_mm + MARK_MM * np.array([[-1, -1], [1, 1], [-1, 1], [1, -1]])
            ends = project(corners, BALL_RADIUS_MM)
            _polyline(shown, ends[:2], MISS_COLOUR, closed=False, thickness=3)
            _polyline(shown, ends[2:], MISS_COLOUR, closed=False, thickness=3)
        elif event.kind is EventKind.STOP:  # where the ball comes to rest
            ring = project(_circle(event.position_mm, BALL_RADIUS_MM), BALL_RADIUS_MM)
            _polyline(shown, ring, _event_colour(event, colour), closed=True, thickness=2)
        else:  # a cushion
            mark = project(_circle(event.position_mm, MARK_MM / 2, 12), BALL_RADIUS_MM)
            cv2.fillPoly(shown, [_pixels(mark)], _event_colour(event, colour), cv2.LINE_AA)
    return shown


def draw_aim_point(view: Image, aim_mm: FloatArray, project: Projection) -> Image:
    """A copy of the view with a cross at the aim point."""
    shown = view.copy()
    arms = aim_mm + MARK_MM * np.array([[-1, 0], [1, 0], [0, -1], [0, 1]])
    ends = project(arms, BALL_RADIUS_MM)
    _polyline(shown, ends[:2], AIM_COLOUR, closed=False, thickness=1)
    _polyline(shown, ends[2:], AIM_COLOUR, closed=False, thickness=1)
    return shown


def camera_projection(calibration: Calibration) -> Projection:
    """Table points at a height to camera pixels."""

    def project(points_mm: FloatArray, height_mm: float) -> FloatArray:
        return table_to_image(points_mm, calibration.pose, calibration.intrinsics, height_mm)

    return project


def top_down_projection(px_per_mm: float) -> Projection:
    """Table points to top-down view pixels (the height does not matter there)."""

    def project(points_mm: FloatArray, height_mm: float) -> FloatArray:  # noqa: ARG001 - a Projection
        return np.asarray(np.atleast_2d(points_mm) * px_per_mm, dtype=np.float64)

    return project


def describe(prediction: ShotPrediction) -> str:
    """A one-line summary: which ball is hit, and what gets potted."""
    cue = next(path.ball for path in prediction.paths if path.is_cue)
    scratch = any(event.kind is EventKind.POCKET for event in prediction.events_of(cue))
    if prediction.object_ball is None:
        return "cue ball potted" if scratch else "misses every ball"
    first = prediction.events_of(cue)[0]
    parts = [f"hits {prediction.object_ball} ({first.confidence:.0%})"]
    pot = next(
        (e for e in prediction.events_of(prediction.object_ball) if e.kind is EventKind.POCKET),
        None,
    )
    if pot is not None:
        parts.append(f"pots it ({pot.confidence:.0%})")
    if scratch:
        parts.append("cue ball potted")
    return ", ".join(parts)


def draw_cue_line(view: Image, tip_px: FloatArray, end_px: FloatArray) -> Image:
    """A copy of the camera view with the detected shaft marked."""
    shown = view.copy()
    _polyline(shown, np.array([tip_px, end_px]), CUE_LINE_COLOUR, closed=False, thickness=1)
    return shown


def blend(base: Image, drawn: Image, opacity: float) -> Image:
    """``drawn`` over ``base`` at the given opacity."""
    return np.asarray(cv2.addWeighted(drawn, opacity, base, 1.0 - opacity, 0.0), dtype=np.uint8)
