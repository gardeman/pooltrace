"""Synthetic camera and scene rendering, giving ground truth for calibration tests."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.intrinsics import Intrinsics

if TYPE_CHECKING:
    from pooltrace.types import FloatArray, Image

IMAGE_SIZE = (1280, 720)
BACKGROUND = (40, 40, 40)
RAIL = (30, 60, 110)
CLOTH = (40, 140, 40)
BALL = (235, 235, 235)
RAIL_MM = 150.0
SUBPIXEL_SHIFT = 4
SUPERSAMPLE = 4
"""Scenes are drawn this many times larger and averaged down, so edges are anti-aliased
by exact pixel coverage (``LINE_AA`` fills sit about 0.7 px outside the polygon)."""


def true_intrinsics(fx: float = 900.0, fy: float = 905.0) -> Intrinsics:
    width, height = IMAGE_SIZE
    matrix = np.array(
        [[fx, 0.0, width / 2 + 7.0], [0.0, fy, height / 2 - 5.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    return Intrinsics(matrix, np.zeros(5), IMAGE_SIZE, rms_error=0.0)


@dataclass(frozen=True)
class SyntheticCamera:
    """A camera looking at a target point, with the table frame as world frame."""

    intrinsics: Intrinsics
    rotation: FloatArray
    """World-to-camera rotation."""
    centre: FloatArray
    """Camera position in world (table) coordinates, mm."""

    @property
    def rvec(self) -> FloatArray:
        vector, _ = cv2.Rodrigues(self.rotation)
        return np.asarray(vector, dtype=np.float64).reshape(3)

    @property
    def tvec(self) -> FloatArray:
        return np.asarray(-self.rotation @ self.centre, dtype=np.float64)

    @property
    def height_mm(self) -> float:
        return abs(float(self.centre[2]))

    @property
    def tilt_deg(self) -> float:
        return math.degrees(math.acos(abs(float(self.rotation[2, 2]))))

    def project(self, points: FloatArray) -> FloatArray:
        points3 = np.atleast_2d(points).astype(np.float64)
        if points3.shape[1] == 2:
            points3 = np.column_stack([points3, np.zeros(len(points3))])
        projected, _ = cv2.projectPoints(
            points3,
            self.rvec,
            self.tvec,
            self.intrinsics.camera_matrix,
            self.intrinsics.dist_coeffs,
        )
        return np.asarray(projected, dtype=np.float64).reshape(-1, 2)


def look_at(intrinsics: Intrinsics, centre: FloatArray, target: FloatArray) -> SyntheticCamera:
    """A camera at ``centre`` looking at ``target``, with image x along table x."""
    z_axis = target - centre
    z_axis = z_axis / np.linalg.norm(z_axis)
    x_axis = np.array([1.0, 0.0, 0.0]) - z_axis[0] * z_axis
    x_axis = x_axis / np.linalg.norm(x_axis)
    y_axis = np.cross(z_axis, x_axis)
    rotation = np.vstack([x_axis, y_axis, z_axis])
    return SyntheticCamera(intrinsics, rotation, centre.astype(np.float64))


def angled_camera(
    length_mm: float,
    width_mm: float,
    height_mm: float = 2500.0,
    offset_mm: float = 900.0,
    intrinsics: Intrinsics | None = None,
) -> SyntheticCamera:
    """A ceiling camera above and beyond one long side, looking at the table centre.

    The camera sits on the negative z side so the table corners, in table order,
    appear clockwise from the top-left in the image.
    """
    centre = np.array([length_mm / 2 + 120.0, width_mm + offset_mm, -height_mm])
    target = np.array([length_mm / 2, width_mm / 2, 0.0])
    return look_at(intrinsics or true_intrinsics(), centre, target)


def _supersampled(points: FloatArray) -> FloatArray:
    """Image points in the supersampled canvas, keeping pixel centres aligned."""
    return (points + 0.5) * SUPERSAMPLE - 0.5


def _fill(canvas: Image, polygon: FloatArray, colour: tuple[int, int, int]) -> None:
    scaled = _supersampled(polygon) * (1 << SUBPIXEL_SHIFT)
    points = np.round(scaled).astype(np.int32).reshape(-1, 1, 2)
    cv2.fillPoly(canvas, [points], colour, lineType=cv2.LINE_8, shift=SUBPIXEL_SHIFT)


def render_table(
    camera: SyntheticCamera,
    length_mm: float,
    width_mm: float,
    balls: FloatArray | None = None,
    *,
    cloth: tuple[int, int, int] = CLOTH,
    seed: int = 0,
) -> Image:
    """Render the playfield, rails and optional balls (Nx2 table mm) with noise and shading."""
    width, height = camera.intrinsics.image_size
    canvas = np.full((height * SUPERSAMPLE, width * SUPERSAMPLE, 3), BACKGROUND, dtype=np.uint8)
    rail = np.array(
        [
            [-RAIL_MM, -RAIL_MM],
            [length_mm + RAIL_MM, -RAIL_MM],
            [length_mm + RAIL_MM, width_mm + RAIL_MM],
            [-RAIL_MM, width_mm + RAIL_MM],
        ]
    )
    _fill(canvas, camera.project(rail), RAIL)
    playfield = np.array([[0.0, 0.0], [length_mm, 0.0], [length_mm, width_mm], [0.0, width_mm]])
    _fill(canvas, camera.project(playfield), cloth)
    if balls is not None:
        from pooltrace.table import BALL_RADIUS_MM  # noqa: PLC0415 - keeps the helper light

        for ball in np.atleast_2d(balls):
            centre3 = np.array([ball[0], ball[1], -BALL_RADIUS_MM])
            centre_px = camera.project(centre3)[0]
            distance = float(np.linalg.norm(centre3 - camera.centre))
            radius_px = BALL_RADIUS_MM * camera.intrinsics.fx / distance
            centre_canvas = _supersampled(centre_px) * (1 << SUBPIXEL_SHIFT)
            cv2.circle(
                canvas,
                (round(centre_canvas[0]), round(centre_canvas[1])),
                round(radius_px * SUPERSAMPLE * (1 << SUBPIXEL_SHIFT)),
                BALL,
                -1,
                cv2.LINE_8,
                SUBPIXEL_SHIFT,
            )
    image = cv2.resize(canvas, (width, height), interpolation=cv2.INTER_AREA)
    shading = np.linspace(0.85, 1.1, width, dtype=np.float64)[None, :, None]
    rng = np.random.default_rng(seed)
    noisy = image.astype(np.float64) * shading + rng.normal(0.0, 4.0, image.shape)
    return np.clip(noisy, 0, 255).astype(np.uint8)


def checkerboard_image(
    pattern: tuple[int, int], square_mm: float, px_per_mm: float
) -> tuple[Image, FloatArray]:
    """A checkerboard with a white margin, and the board-mm to image-px homography.

    The board's first inner corner is at board coordinates (0, 0) mm.
    """
    columns, rows = pattern
    squares_x, squares_y = columns + 1, rows + 1
    margin_mm = square_mm
    width_mm = squares_x * square_mm + 2 * margin_mm
    height_mm = squares_y * square_mm + 2 * margin_mm
    size = (round(width_mm * px_per_mm), round(height_mm * px_per_mm))
    board = np.full((size[1], size[0]), 255, dtype=np.uint8)
    square_px = square_mm * px_per_mm
    margin_px = margin_mm * px_per_mm
    for row in range(squares_y):
        for column in range(squares_x):
            if (row + column) % 2 == 0:
                x0 = round(margin_px + column * square_px)
                y0 = round(margin_px + row * square_px)
                board[y0 : round(y0 + square_px), x0 : round(x0 + square_px)] = 0
    origin_mm = margin_mm + square_mm
    mm_to_px = np.array(
        [
            [px_per_mm, 0.0, origin_mm * px_per_mm],
            [0.0, px_per_mm, origin_mm * px_per_mm],
            [0.0, 0.0, 1.0],
        ]
    )
    return board, mm_to_px


def render_checkerboard_views(
    intrinsics: Intrinsics, pattern: tuple[int, int], square_mm: float, count: int = 12
) -> list[Image]:
    """Views of a checkerboard at varied poses, rendered with exact intrinsics."""
    board, mm_to_px = checkerboard_image(pattern, square_mm, px_per_mm=4.0)
    rng = np.random.default_rng(1)
    columns, rows = pattern
    board_centre = np.array([(columns - 1) * square_mm / 2, (rows - 1) * square_mm / 2, 0.0])
    width, height = intrinsics.image_size
    views: list[Image] = []
    for index in range(count):
        angles = np.radians(rng.uniform(-35, 35, size=3))
        angles[2] = np.radians(rng.uniform(-20, 20))
        rotation, _ = cv2.Rodrigues(angles)
        distance = rng.uniform(450, 700)
        shift = np.array([rng.uniform(-90, 90), rng.uniform(-50, 50), distance])
        translation = shift - rotation @ board_centre
        extrinsic = np.column_stack([rotation[:, 0], rotation[:, 1], translation])
        board_mm_to_image = intrinsics.camera_matrix @ extrinsic
        board_px_to_image = board_mm_to_image @ np.linalg.inv(mm_to_px)
        view = cv2.warpPerspective(
            board, board_px_to_image, (width, height), flags=cv2.INTER_AREA, borderValue=128
        )
        noise = np.random.default_rng(index).normal(0.0, 2.0, view.shape)
        noisy = np.clip(view.astype(np.float64) + noise, 0, 255).astype(np.uint8)
        views.append(np.asarray(cv2.cvtColor(noisy, cv2.COLOR_GRAY2BGR), dtype=np.uint8))
    return views
