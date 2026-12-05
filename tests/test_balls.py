"""Ball detection and cue-ball classification on synthetic renders (claims C2, C4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.balls import Ball, BallDetector
from pooltrace.table import BALL_DIAMETER_MM, BALL_RADIUS_MM, STANDARD_SIZES, TableSize
from tests.synthetic import (
    CUE_STYLE,
    OBJECT_STYLES,
    SyntheticCamera,
    angled_camera,
    hd_intrinsics,
    render_table,
)

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

MAX_ERROR_MM = 10.0
MATCH_MM = 30.0
PLACEMENTS = [(1700.0, 400.0), (1600.0, 300.0), (2000.0, 600.0)]
"""Camera height and distance beyond the long side (mm) for a 7 ft table: like the real
table, lower and closer, and higher and further away. They scale with the table, so
the camera always sees the whole playfield, as calibration requires."""


def layout(size: TableSize, seed: int = 0) -> FloatArray:
    """Cue ball first, then 15 object balls: a touching triangle, a touching pair, one
    ball on each cushion, and the rest scattered without overlapping."""
    r, d = BALL_RADIUS_MM, BALL_DIAMETER_MM
    length, width = size.length_mm, size.width_mm
    fixed = [
        [length * 0.7, width * 0.5],
        [length * 0.25, width * 0.4],
        [length * 0.25 + d, width * 0.4],
        [length * 0.25 + d / 2, width * 0.4 + d * np.sqrt(3) / 2],
        [length * 0.5, width * 0.7],
        [length * 0.5 + d, width * 0.7],
        [length * 0.4, r],
        [length * 0.6, width - r],
        [r, width * 0.3],
        [length - r, width * 0.65],
    ]
    rng = np.random.default_rng(seed)
    balls = [np.array(point) for point in fixed]
    while len(balls) < 1 + len(OBJECT_STYLES):
        point = rng.uniform([r, r], [length - r, width - r])
        if all(np.hypot(*(point - other)) > d + 5 for other in balls):
            balls.append(point)
    return np.array(balls)


def placed_camera(size: TableSize, height_mm: float, offset_mm: float) -> SyntheticCamera:
    scale = size.length_mm / STANDARD_SIZES[0].length_mm
    return angled_camera(
        size.length_mm,
        size.width_mm,
        height_mm * scale,
        offset_mm * scale,
        intrinsics=hd_intrinsics(),
    )


def scene(
    size: TableSize, height_mm: float, offset_mm: float, seed: int = 0
) -> tuple[SyntheticCamera, calib.Calibration, FloatArray, np.ndarray]:
    camera = placed_camera(size, height_mm, offset_mm)
    corners = camera.project(
        np.array(
            [[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]],
            dtype=np.float64,
        )
    )
    calibration = calib.build_calibration(
        corners, camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    truth = layout(size, seed)
    frame = render_table(
        camera,
        size.length_mm,
        size.width_mm,
        truth,
        styles=[CUE_STYLE, *OBJECT_STYLES],
        cushions=True,
        seed=seed,
    )
    return camera, calibration, in_calibration_frame(truth, calibration, camera), frame


def in_calibration_frame(
    points: FloatArray, calibration: calib.Calibration, camera: SyntheticCamera
) -> FloatArray:
    """Ground truth in the calibration's table frame, which may start at either end."""
    first_corner = camera.project(np.zeros((1, 2)))[0]
    if np.hypot(*(calibration.image_corners[0] - first_corner)) < 1.0:
        return points
    return np.array([calibration.table.length_mm, calibration.table.width_mm]) - points


def match(balls: list[Ball], truth: FloatArray) -> list[float | None]:
    """Distance from each true ball to the nearest detection, or ``None`` if none is near."""
    if not balls:
        return [None] * len(truth)
    found = np.array([ball.position_mm for ball in balls])
    errors: list[float | None] = []
    for point in truth:
        distance = float(np.min(np.hypot(*(found - point).T)))
        errors.append(distance if distance <= MATCH_MM else None)
    return errors


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize(
    ("height_mm", "offset_mm"), PLACEMENTS, ids=["like-table", "low-close", "high-far"]
)
def test_every_ball_is_found_within_ten_millimetres(
    size: TableSize, height_mm: float, offset_mm: float
) -> None:
    _, calibration, truth, frame = scene(size, height_mm, offset_mm)

    balls = BallDetector(calibration).detect(frame)

    errors = match(balls, truth)
    assert None not in errors, f"missed balls at {truth[[e is None for e in errors]]}"
    assert len(balls) == len(truth), "extra detections"
    assert max(e for e in errors if e is not None) <= MAX_ERROR_MM


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_exactly_the_cue_ball_is_classified_as_the_cue_ball(seed: int) -> None:
    _, calibration, truth, frame = scene(STANDARD_SIZES[1], *PLACEMENTS[0], seed=seed)

    balls = BallDetector(calibration).detect(frame)

    cues = [ball for ball in balls if ball.is_cue]
    assert len(cues) == 1
    assert np.hypot(*(cues[0].position_mm - truth[0])) <= MAX_ERROR_MM


def test_an_empty_table_has_no_balls() -> None:
    size = STANDARD_SIZES[0]
    camera = placed_camera(size, *PLACEMENTS[0])
    _, calibration, _, _ = scene(size, *PLACEMENTS[0])

    frame = render_table(camera, size.length_mm, size.width_mm, cushions=True)

    assert BallDetector(calibration).detect(frame) == []


def test_no_cue_ball_is_claimed_without_one() -> None:
    _, calibration, truth, _frame = scene(STANDARD_SIZES[1], *PLACEMENTS[0])
    camera = placed_camera(STANDARD_SIZES[1], *PLACEMENTS[0])
    without_cue = render_table(
        camera,
        STANDARD_SIZES[1].length_mm,
        STANDARD_SIZES[1].width_mm,
        layout(STANDARD_SIZES[1])[1:],
        styles=list(OBJECT_STYLES),
        cushions=True,
    )

    balls = BallDetector(calibration).detect(without_cue)

    assert len(balls) == len(truth) - 1
    assert not any(ball.is_cue for ball in balls)


def matched_error(found: list[Ball], truth: FloatArray) -> float:
    positions = np.array([ball.position_mm for ball in found])
    assert len(positions) == len(truth)
    return max(float(np.min(np.hypot(*(positions - point).T))) for point in truth)


def test_incremental_detection_follows_a_moved_ball_and_keeps_the_rest() -> None:
    size = STANDARD_SIZES[0]
    camera, calibration, truth, first = scene(size, 1700.0, 400.0)
    detector = BallDetector(calibration)
    full = BallDetector(calibration).detect(first)

    same = detector.follow_view(detector.ball_plane_view(first), first.shape)
    again = detector.follow_view(detector.ball_plane_view(first), first.shape)
    moved_truth = truth.copy()
    moved_truth[0] = moved_truth[0] + np.array([180.0, 60.0])  # the cue ball rolls on
    moved = render_table(
        camera, size.length_mm, size.width_mm,
        in_calibration_frame(moved_truth, calibration, camera),  # its own inverse
        styles=[CUE_STYLE, *OBJECT_STYLES], cushions=True, seed=0,
    )  # fmt: skip
    followed = detector.follow_view(detector.ball_plane_view(moved), moved.shape)

    assert [b.position_mm.tolist() for b in same] == [b.position_mm.tolist() for b in full]
    assert [b.position_mm.tolist() for b in again] == [b.position_mm.tolist() for b in same]
    assert matched_error(followed, moved_truth) < 10.0
    assert sum(b.is_cue for b in followed) == 1
    cue = next(b for b in followed if b.is_cue)
    assert np.hypot(*(cue.position_mm - moved_truth[0])) < 10.0
