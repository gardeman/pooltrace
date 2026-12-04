"""Manual corner fallback (claim C6)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.manual import CornerPicker
from pooltrace.table import STANDARD_SIZES
from tests.synthetic import angled_camera


def click(picker: CornerPicker, x: float, y: float) -> None:
    picker.on_mouse(cv2.EVENT_LBUTTONDOWN, round(x), round(y), 0, None)


def test_clicks_are_collected_and_ordered_without_a_display() -> None:
    picker = CornerPicker()
    for x, y in [(900, 600), (100, 100), (100, 600), (900, 100)]:
        click(picker, x, y)
    assert picker.done
    np.testing.assert_array_equal(
        picker.corners(), [[100, 100], [900, 100], [900, 600], [100, 600]]
    )


def test_right_click_undoes_and_extra_clicks_are_ignored() -> None:
    picker = CornerPicker()
    click(picker, 1, 1)
    click(picker, 2, 2)
    picker.on_mouse(cv2.EVENT_RBUTTONDOWN, 0, 0, 0, None)
    assert picker.points == [(1.0, 1.0)]
    for point in [(3, 3), (4, 4), (5, 5), (6, 6)]:
        click(picker, *point)
    assert len(picker.points) == 4


def test_corners_are_unavailable_before_four_clicks() -> None:
    picker = CornerPicker()
    click(picker, 1, 1)
    with pytest.raises(ValueError, match="need 4 corners"):
        picker.corners()


def test_manual_and_automatic_corners_give_the_same_calibration() -> None:
    """Clicked corners go through build_calibration, the same path as detected ones."""
    size = STANDARD_SIZES[1]
    camera = angled_camera(size.length_mm, size.width_mm)
    truth = camera.project(
        np.array([[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]])
    )
    picker = CornerPicker()
    for x, y in truth[::-1]:  # clicked in any order
        picker.add(float(x), float(y))

    manual = calib.build_calibration(
        picker.corners(), camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    automatic = calib.build_calibration(truth, camera.intrinsics, size, calib.CornerSource.AUTO)

    np.testing.assert_allclose(manual.image_to_table, automatic.image_to_table, atol=1e-9)
    assert manual.pose.height_mm == pytest.approx(automatic.pose.height_mm)
    assert manual.pose.height_mm == pytest.approx(camera.height_mm, rel=1e-3)
