"""Homography, camera pose and ball-height correction (claim C4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace.outline import detect_playfield
from pooltrace.pose import (
    homography,
    image_to_table,
    orient_corners,
    solve_pose,
    table_point_at_height,
)
from pooltrace.table import BALL_RADIUS_MM, STANDARD_SIZES, TableSize
from tests.synthetic import SyntheticCamera, angled_camera, render_table

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

HEIGHT_TOLERANCE = 0.02
TILT_TOLERANCE_DEG = 1.0
BALL_TOLERANCE_MM = 2.0
CAMERAS = [(2500.0, 900.0), (2200.0, 1400.0), (3000.0, 600.0)]


def detected_corners(camera: SyntheticCamera, size: TableSize) -> FloatArray:
    detection = detect_playfield(render_table(camera, size.length_mm, size.width_mm))
    assert detection.corners is not None, detection.reason
    return detection.corners


def true_corners(camera: SyntheticCamera, size: TableSize) -> FloatArray:
    return camera.project(
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
    )


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize(("height_mm", "offset_mm"), CAMERAS)
def test_pose_from_detected_corners_recovers_height_and_tilt(
    size: TableSize, height_mm: float, offset_mm: float
) -> None:
    camera = angled_camera(size.length_mm, size.width_mm, height_mm, offset_mm)
    corners = orient_corners(detected_corners(camera, size), camera.intrinsics)

    pose = solve_pose(corners, size.length_mm, size.width_mm, camera.intrinsics)

    assert pose.height_mm == pytest.approx(camera.height_mm, rel=HEIGHT_TOLERANCE)
    assert abs(pose.tilt_deg - camera.tilt_deg) <= TILT_TOLERANCE_DEG


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize(("height_mm", "offset_mm"), CAMERAS)
def test_ball_height_correction_finds_the_ball_within_two_millimetres(
    size: TableSize, height_mm: float, offset_mm: float
) -> None:
    camera = angled_camera(size.length_mm, size.width_mm, height_mm, offset_mm)
    corners = orient_corners(detected_corners(camera, size), camera.intrinsics)
    pose = solve_pose(corners, size.length_mm, size.width_mm, camera.intrinsics)
    balls = np.array(
        [
            [size.length_mm * 0.25, size.width_mm * 0.3],
            [size.length_mm * 0.5, size.width_mm * 0.5],
            [size.length_mm * 0.8, size.width_mm * 0.85],
        ]
    )

    for ball in balls:
        image_point = camera.project(np.array([ball[0], ball[1], -BALL_RADIUS_MM]))[0]
        corrected = table_point_at_height(image_point, pose, camera.intrinsics)
        assert np.linalg.norm(corrected - ball) <= BALL_TOLERANCE_MM


def test_without_correction_a_ball_centre_is_displaced() -> None:
    """The correction matters: the cloth-plane homography puts the ball centre elsewhere."""
    size = STANDARD_SIZES[1]
    camera = angled_camera(size.length_mm, size.width_mm)
    corners = true_corners(camera, size)
    ball = np.array([size.length_mm * 0.8, size.width_mm * 0.2])
    image_point = camera.project(np.array([ball[0], ball[1], -BALL_RADIUS_MM]))
    on_cloth = image_to_table(homography(corners, size.length_mm, size.width_mm), image_point)[0]
    assert np.linalg.norm(on_cloth - ball) > 10 * BALL_TOLERANCE_MM


def test_homography_maps_the_corners_to_table_millimetres() -> None:
    size = STANDARD_SIZES[2]
    camera = angled_camera(size.length_mm, size.width_mm)
    corners = true_corners(camera, size)
    mapped = image_to_table(homography(corners, size.length_mm, size.width_mm), corners)
    expected = np.array(
        [[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]]
    )
    np.testing.assert_allclose(mapped, expected, atol=1e-3)


@pytest.mark.parametrize("roll", [0, 1, 2, 3])
def test_orientation_puts_a_long_side_first(roll: int) -> None:
    size = STANDARD_SIZES[1]
    camera = angled_camera(size.length_mm, size.width_mm)
    corners = np.roll(true_corners(camera, size), roll, axis=0)

    oriented = orient_corners(corners, camera.intrinsics)

    # A long side runs between corners 0-1, both in table order and in reverse.
    long_sides = {(0, 1), (1, 0), (2, 3), (3, 2)}
    truth = true_corners(camera, size)
    first = int(np.argmin(np.linalg.norm(truth - oriented[0], axis=1)))
    second = int(np.argmin(np.linalg.norm(truth - oriented[1], axis=1)))
    assert (first, second) in long_sides
