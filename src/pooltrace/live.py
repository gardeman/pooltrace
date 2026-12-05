"""Rendering of the live view: the camera view and the top-down view, with the balls.

Kept free of windows and key handling so it can be tested without a display; the CLI
only shows the returned images.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.overlay import (
    camera_projection,
    describe,
    draw_aim_point,
    draw_prediction,
    top_down_projection,
)
from pooltrace.pose import table_to_image
from pooltrace.table import BALL_RADIUS_MM
from pooltrace.warp import top_down

if TYPE_CHECKING:
    from pooltrace.calibration import Calibration
    from pooltrace.physics import ShotPrediction
    from pooltrace.tracking import TableState
    from pooltrace.types import FloatArray, Image

TOP_DOWN_PX_PER_MM = 0.4
GREEN = (0, 255, 0)
RED = (0, 0, 255)
YELLOW = (0, 255, 255)
WHITE = (255, 255, 255)
MAGENTA = (255, 0, 255)
CUE_COLOUR = WHITE
BALL_COLOUR = MAGENTA
"""Object balls are ringed in magenta, which no ball or cloth colour comes close to."""
AIM_HELP = "drag to aim; , . turn 0.1 deg; < > 1 deg; c clears"
SETTLED_TEXT = "settled"
MOVING_TEXT = "moving"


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


def draw_balls(
    frame: Image, calibration: Calibration, state: TableState, warning: str = ""
) -> Image:
    """A copy of the camera frame with each ball ringed and numbered, and the table state.

    The cue ball is ringed in white, other balls in magenta; balls that are not seen in
    this frame (coasting) get a thin ring.
    """
    shown = frame.copy()
    if state.balls:
        centres = table_to_image(
            np.array([ball.position_mm for ball in state.balls]),
            calibration.pose,
            calibration.intrinsics,
        )
        edges = table_to_image(
            np.array([ball.position_mm for ball in state.balls]) + np.array([BALL_RADIUS_MM, 0.0]),
            calibration.pose,
            calibration.intrinsics,
        )
        for ball, centre, edge in zip(state.balls, centres, edges, strict=True):
            radius = max(3, round(float(np.hypot(*(edge - centre))) * 1.15))
            point = (round(float(centre[0])), round(float(centre[1])))
            colour = CUE_COLOUR if ball.is_cue else BALL_COLOUR
            cv2.circle(shown, point, radius, colour, 2 if ball.visible else 1)
            cv2.putText(
                shown,
                str(ball.id),
                (point[0] + radius, point[1] - radius),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                colour,
                1,
            )
    status = SETTLED_TEXT if state.settled else MOVING_TEXT
    return caption(
        shown,
        warning or f"{len(state.balls)} balls, {status}",
        RED if warning else (GREEN if state.settled else YELLOW),
    )


def draw_balls_top_down(view: Image, state: TableState, px_per_mm: float) -> Image:
    """A copy of the top-down view with each ball drawn at its table position."""
    shown = view.copy()
    radius = max(2, round(BALL_RADIUS_MM * px_per_mm))
    for ball in state.balls:
        point = (
            round(float(ball.position_mm[0]) * px_per_mm),
            round(float(ball.position_mm[1]) * px_per_mm),
        )
        colour = CUE_COLOUR if ball.is_cue else BALL_COLOUR
        cv2.circle(shown, point, radius, colour, 2 if ball.visible else 1)
        cv2.putText(
            shown,
            str(ball.id),
            (point[0] + radius, point[1]),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            colour,
            1,
        )
    return shown


def render_live_views(
    frame: Image,
    calibration: Calibration,
    warning: str = "",
    px_per_mm: float = TOP_DOWN_PX_PER_MM,
    state: TableState | None = None,
) -> tuple[Image, Image]:
    """The camera view (outline, balls, state or warning) and the top-down view for one frame."""
    camera_view = draw_outline(frame, calibration.image_corners, GREEN)
    if state is not None:
        camera_view = draw_balls(camera_view, calibration, state, warning)
    elif warning:
        camera_view = caption(camera_view, warning, RED)
    table_mm = (calibration.table.length_mm, calibration.table.width_mm)
    top_down_view = top_down(frame, calibration.image_to_table, table_mm, px_per_mm)
    if state is not None:
        top_down_view = draw_balls_top_down(top_down_view, state, px_per_mm)
    return camera_view, top_down_view


def footer(frame: Image, text: str, colour: tuple[int, int, int] = YELLOW) -> Image:
    """A copy of the frame with a line of text in the bottom-left corner."""
    shown = frame.copy()
    position = (10, shown.shape[0] - 15)
    cv2.putText(shown, text, position, cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
    return shown


def add_shot_overlay(
    views: tuple[Image, Image],
    calibration: Calibration,
    prediction: ShotPrediction | None,
    aim_mm: FloatArray | None,
    px_per_mm: float = TOP_DOWN_PX_PER_MM,
) -> tuple[Image, Image]:
    """The camera and top-down views with the aim point, the prediction and its summary."""
    camera_view, top_down_view = views
    projections = (camera_projection(calibration), top_down_projection(px_per_mm))
    shown = []
    for view, project in zip((camera_view, top_down_view), projections, strict=True):
        if prediction is not None:
            view = draw_prediction(view, prediction, calibration.table, project)  # noqa: PLW2901 - each step returns a copy
        if aim_mm is not None:
            view = draw_aim_point(view, aim_mm, project)  # noqa: PLW2901 - each step returns a copy
        shown.append(view)
    text = describe(prediction) if prediction is not None else AIM_HELP
    return footer(shown[0], text, WHITE), shown[1]
