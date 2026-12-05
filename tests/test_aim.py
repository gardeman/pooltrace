"""The manual aim and the prediction for a table state (ADR-0006)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace.aim import (
    COARSE_TURN_DEG,
    FINE_TURN_DEG,
    ManualAim,
)

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

CUE_MM = np.array([500.0, 300.0])


def target(aim: ManualAim) -> FloatArray:
    assert aim.target_mm is not None
    return aim.target_mm


def bearing_deg(direction: FloatArray) -> float:
    return math.degrees(math.atan2(direction[1], direction[0]))


def test_dragging_moves_the_aim_point_until_released() -> None:
    aim = ManualAim()
    aim.drag(np.array([1.0, 1.0]))  # not pressed: ignored
    assert aim.target_mm is None

    aim.press(np.array([900.0, 300.0]))
    aim.drag(np.array([900.0, 500.0]))
    aim.release()
    aim.drag(np.array([100.0, 100.0]))

    assert target(aim) == pytest.approx([900.0, 500.0])


def test_the_aim_runs_from_the_cue_ball_through_the_aim_point() -> None:
    aim = ManualAim()
    assert aim.direction(CUE_MM) is None
    aim.press(CUE_MM + np.array([300.0, 300.0]))

    direction = aim.direction(CUE_MM)

    assert direction is not None
    assert bearing_deg(direction) == pytest.approx(45.0)
    aim.press(CUE_MM + 0.5)
    assert aim.direction(CUE_MM) is None


@pytest.mark.parametrize(
    ("key", "turn"),
    [(".", FINE_TURN_DEG), (",", -FINE_TURN_DEG), (">", COARSE_TURN_DEG), ("<", -COARSE_TURN_DEG)],
)
def test_keys_turn_the_aim_about_the_cue_ball(key: str, turn: float) -> None:
    aim = ManualAim()
    aim.press(CUE_MM + np.array([400.0, 0.0]))

    assert aim.handle_key(ord(key), CUE_MM)

    direction = aim.direction(CUE_MM)
    assert direction is not None
    assert bearing_deg(direction) == pytest.approx(turn)
    assert np.hypot(*(target(aim) - CUE_MM)) == pytest.approx(400.0)


def test_c_clears_the_aim_and_other_keys_are_not_taken() -> None:
    aim = ManualAim()
    aim.press(np.array([900.0, 300.0]))

    assert not aim.handle_key(ord("q"), CUE_MM)
    assert aim.target_mm is not None
    assert aim.handle_key(ord("c"), CUE_MM)
    assert aim.target_mm is None


def test_the_mouse_callback_maps_view_pixels_to_the_table() -> None:
    aim = ManualAim()
    callback = aim.mouse_callback(lambda x, y: np.array([x * 2.5, y * 2.5]))

    callback(cv2.EVENT_LBUTTONDOWN, 100, 40, 0, None)
    assert target(aim) == pytest.approx([250.0, 100.0])
    callback(cv2.EVENT_MOUSEMOVE, 120, 40, 0, None)
    callback(cv2.EVENT_LBUTTONUP, 140, 40, 0, None)
    callback(cv2.EVENT_MOUSEMOVE, 400, 400, 0, None)

    assert target(aim) == pytest.approx([350.0, 100.0])
