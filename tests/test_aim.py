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
    cue_ball,
    predict_for_state,
)
from pooltrace.table import size_by_name
from pooltrace.tracking import TableState, TrackedBall

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

TABLE = size_by_name("7ft")
CUE_MM = np.array([500.0, 300.0])


def tracked(ball_id: int, x: float, y: float, *, is_cue: bool = False) -> TrackedBall:
    return TrackedBall(
        id=ball_id,
        position_mm=np.array([x, y]),
        velocity_mm_s=np.zeros(2),
        is_cue=is_cue,
        visible=True,
    )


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


def test_a_settled_table_with_a_cue_ball_and_an_aim_gets_a_prediction() -> None:
    balls = [tracked(4, 900.0, 300.0), tracked(7, 500.0, 300.0, is_cue=True)]
    aim = ManualAim()
    aim.press(np.array([1500.0, 300.0]))

    prediction = predict_for_state(TableState(balls, settled=True), aim, TABLE)

    assert prediction is not None
    assert prediction.object_ball == 4
    assert {path.ball for path in prediction.paths} == {4, 7}
    assert next(path for path in prediction.paths if path.ball == 7).is_cue


def test_there_is_no_prediction_while_moving_without_a_cue_ball_or_without_an_aim() -> None:
    aim = ManualAim()
    aim.press(np.array([1500.0, 300.0]))
    cue = tracked(7, 500.0, 300.0, is_cue=True)
    other = tracked(4, 900.0, 300.0)

    assert predict_for_state(TableState([cue, other], settled=False), aim, TABLE) is None
    assert predict_for_state(TableState([other], settled=True), aim, TABLE) is None
    assert predict_for_state(TableState([cue, other], settled=True), ManualAim(), TABLE) is None
    assert cue_ball(TableState([other, cue], settled=True)) == cue
