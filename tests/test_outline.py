"""Automatic playfield detection (claim C3)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace.outline import detect_playfield
from pooltrace.table import STANDARD_SIZES, TableSize
from tests.synthetic import angled_camera, render_table

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

CORNER_TOLERANCE_PX = 3.0
BLUE_CLOTH = (150, 90, 20)


def max_corner_error(detected: FloatArray, truth: FloatArray) -> float:
    """Largest corner distance, allowing the detected order to start at any corner."""
    return min(
        float(np.max(np.linalg.norm(np.roll(detected, k, axis=0) - truth, axis=1)))
        for k in range(4)
    )


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize(("height_mm", "offset_mm"), [(2500.0, 900.0), (2200.0, 1400.0)])
def test_corners_of_an_angled_table_are_within_three_pixels(
    size: TableSize, height_mm: float, offset_mm: float
) -> None:
    camera = angled_camera(size.length_mm, size.width_mm, height_mm, offset_mm)
    frame = render_table(camera, size.length_mm, size.width_mm)
    truth = camera.project(
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
    )

    detection = detect_playfield(frame)

    assert detection.confident, detection.reason
    assert detection.corners is not None
    assert max_corner_error(detection.corners, truth) <= CORNER_TOLERANCE_PX


def test_blue_cloth_is_detected_too() -> None:
    size = STANDARD_SIZES[1]
    camera = angled_camera(size.length_mm, size.width_mm)
    frame = render_table(camera, size.length_mm, size.width_mm, cloth=BLUE_CLOTH)
    truth = camera.project(
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
    )

    detection = detect_playfield(frame)

    assert detection.confident, detection.reason
    assert detection.corners is not None
    assert max_corner_error(detection.corners, truth) <= CORNER_TOLERANCE_PX


def test_corners_are_ordered_clockwise_from_top_left() -> None:
    size = STANDARD_SIZES[0]
    camera = angled_camera(size.length_mm, size.width_mm)
    detection = detect_playfield(render_table(camera, size.length_mm, size.width_mm))
    assert detection.corners is not None
    top_left, top_right, bottom_right, bottom_left = detection.corners
    assert top_left[0] < top_right[0]
    assert bottom_left[0] < bottom_right[0]
    assert top_left[1] < bottom_left[1]
    assert top_right[1] < bottom_right[1]


def test_no_cloth_gives_low_confidence() -> None:
    rng = np.random.default_rng(0)
    frame = rng.integers(0, 40, size=(720, 1280, 3), dtype=np.uint8)
    detection = detect_playfield(frame)
    assert not detection.confident
    assert detection.corners is None
    assert detection.confidence == 0.0


def test_a_small_cloth_patch_gives_low_confidence() -> None:
    frame = np.full((720, 1280, 3), 40, dtype=np.uint8)
    frame[300:340, 600:660] = (40, 140, 40)
    detection = detect_playfield(frame)
    assert not detection.confident


def test_a_non_quadrilateral_region_gives_low_confidence() -> None:
    import cv2  # noqa: PLC0415

    frame = np.full((720, 1280, 3), 40, dtype=np.uint8)
    cv2.circle(frame, (640, 360), 300, (40, 140, 40), -1)
    detection = detect_playfield(frame)
    assert not detection.confident
