"""Top-down warp (claim C9)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.outline import detect_playfield
from pooltrace.table import STANDARD_SIZES, TableSize
from pooltrace.warp import top_down, top_down_matrix
from tests.synthetic import SyntheticCamera, angled_camera, render_table

if TYPE_CHECKING:
    from pooltrace.types import Image

PX_PER_MM = 0.4
POSITION_TOLERANCE_PX = 2.0
MARKER_MM = 60.0
WHITE = (255, 255, 255)


def marker_frame(size: TableSize, corner_mm: tuple[float, float]) -> tuple[Image, SyntheticCamera]:
    """A rendered table with a white square marker lying on the cloth."""
    camera = angled_camera(size.length_mm, size.width_mm)
    frame = render_table(camera, size.length_mm, size.width_mm)
    x0, y0 = corner_mm
    square = np.array(
        [[x0, y0], [x0 + MARKER_MM, y0], [x0 + MARKER_MM, y0 + MARKER_MM], [x0, y0 + MARKER_MM]]
    )
    polygon = np.round(camera.project(square) * 16).astype(np.int32).reshape(-1, 1, 2)
    cv2.fillPoly(frame, [polygon], WHITE, lineType=cv2.LINE_AA, shift=4)
    return frame, camera


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize("corner_mm", [(200.0, 150.0), (1500.0, 700.0)])
def test_a_marker_on_the_cloth_lands_at_its_table_position(
    size: TableSize, corner_mm: tuple[float, float]
) -> None:
    frame, camera = marker_frame(size, corner_mm)
    detection = detect_playfield(frame)
    assert detection.corners is not None
    calibration = calib.build_calibration(
        detection.corners,
        camera.intrinsics,
        size,
        calib.CornerSource.AUTO,
    )

    view = top_down(frame, calibration.image_to_table, (size.length_mm, size.width_mm), PX_PER_MM)

    assert view.shape[:2] == (round(size.width_mm * PX_PER_MM), round(size.length_mm * PX_PER_MM))
    white = np.argwhere(view.min(axis=2) > 200)
    assert len(white) > 0
    centre_y, centre_x = white.mean(axis=0)
    # The calibration may put the origin at either end of the table (180° symmetry).
    expected = np.array(corner_mm) + MARKER_MM / 2
    candidates = [expected, np.array([size.length_mm, size.width_mm]) - expected]
    errors = [
        float(np.hypot(centre_x - c[0] * PX_PER_MM, centre_y - c[1] * PX_PER_MM))
        for c in candidates
    ]
    assert min(errors) <= POSITION_TOLERANCE_PX


def test_the_table_corners_map_to_the_corners_of_the_view() -> None:
    size = STANDARD_SIZES[1]
    camera = angled_camera(size.length_mm, size.width_mm)
    corners = camera.project(
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
    )
    calibration = calib.build_calibration(
        corners, camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    matrix = top_down_matrix(calibration.image_to_table, PX_PER_MM)
    mapped = cv2.perspectiveTransform(calibration.image_corners.reshape(-1, 1, 2), matrix)
    expected = (
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
        * PX_PER_MM
    )
    np.testing.assert_allclose(np.asarray(mapped).reshape(-1, 2), expected, atol=1e-3)


def test_the_view_is_all_cloth_inside_the_table() -> None:
    size = STANDARD_SIZES[0]
    camera = angled_camera(size.length_mm, size.width_mm)
    frame = render_table(camera, size.length_mm, size.width_mm)
    detection = detect_playfield(frame)
    assert detection.corners is not None
    calibration = calib.build_calibration(
        detection.corners, camera.intrinsics, size, calib.CornerSource.AUTO
    )
    view = top_down(frame, calibration.image_to_table, (size.length_mm, size.width_mm), PX_PER_MM)
    inner = view[5:-5, 5:-5].reshape(-1, 3).astype(np.float64)
    blue, green, red = inner.mean(axis=0)
    assert green > 1.5 * red
    assert green > 1.5 * blue
