"""Geometric shot prediction on constructed shots (ADR-0006)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace.physics import (
    FULL_HIT_SIN,
    MAX_CUSHIONS,
    EventKind,
    PocketSizes,
    ShotPrediction,
    pocket_positions,
    predict_shot,
    rotate,
)
from pooltrace.table import BALL_DIAMETER_MM, BALL_RADIUS_MM, size_by_name

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

TABLE = size_by_name("7ft")
L, W = TABLE.length_mm, TABLE.width_mm
CUE = 0


def predict(
    cue: tuple[float, float], aim: tuple[float, float], **balls: tuple[float, float]
) -> ShotPrediction:
    """Prediction with object balls given as b<id>=(x, y)."""
    return predict_shot(
        TABLE,
        np.array(cue),
        np.array(aim, dtype=np.float64),
        {int(name[1:]): np.array(p, dtype=np.float64) for name, p in balls.items()},
        cue_id=CUE,
    )


def assert_close(actual: FloatArray | None, expected: object) -> None:
    assert actual is not None
    np.testing.assert_allclose(actual, np.asarray(expected, dtype=np.float64), atol=1e-6)


def kinds(prediction: ShotPrediction, ball: int) -> list[EventKind]:
    return [event.kind for event in prediction.events_of(ball)]


def path_of(prediction: ShotPrediction, ball: int) -> FloatArray:
    return next(path.points_mm for path in prediction.paths if path.ball == ball)


def leg_direction(points: FloatArray, leg: int) -> FloatArray:
    step = points[leg + 1] - points[leg]
    return np.asarray(step / np.hypot(*step), dtype=np.float64)


def angle_deg(a: FloatArray, b: FloatArray) -> float:
    return math.degrees(math.acos(float(np.clip(a @ b, -1.0, 1.0))))


def test_a_straight_shot_sends_the_object_ball_on_and_stops_the_cue_ball() -> None:
    prediction = predict((500.0, 495.0), (1.0, 0.0), b1=(1000.0, 495.0))

    assert prediction.object_ball == 1
    assert_close(prediction.ghost_mm, [1000.0 - BALL_DIAMETER_MM, 495.0])
    assert kinds(prediction, CUE) == [EventKind.CONTACT]
    assert_close(path_of(prediction, CUE)[-1], prediction.ghost_mm)
    # The object ball comes back off the end cushion to the cue ball, which stayed put.
    struck = prediction.events_of(1)
    assert [event.kind for event in struck] == [EventKind.CUSHION, EventKind.CONTACT]
    assert_close(struck[0].position_mm, [L - BALL_RADIUS_MM, 495.0])
    assert struck[1].other == CUE
    assert_close(struck[1].position_mm, [1000.0 - BALL_DIAMETER_MM + BALL_DIAMETER_MM, 495.0])


@pytest.mark.parametrize("cut_deg", [10.0, 30.0, 45.0, 60.0])
def test_a_cut_sends_the_balls_apart_at_right_angles(cut_deg: float) -> None:
    offset = BALL_DIAMETER_MM * math.sin(math.radians(cut_deg))

    prediction = predict((500.0, 400.0), (1.0, 0.0), b1=(900.0, 400.0 + offset))

    object_direction = leg_direction(path_of(prediction, 1), 0)
    cue_after = leg_direction(path_of(prediction, CUE), 1)
    assert angle_deg(object_direction, np.array([1.0, 0.0])) == pytest.approx(cut_deg)
    assert angle_deg(object_direction, cue_after) == pytest.approx(90.0)
    assert_close(
        np.hypot(*(np.array([900.0, 400.0 + offset]) - prediction.ghost_mm)), BALL_DIAMETER_MM
    )


def test_the_object_and_cue_ball_always_part_at_right_angles() -> None:
    rng = np.random.default_rng(1)
    checked = 0
    for _ in range(200):
        cue, ball = rng.uniform([100, 100], [L - 100, W - 100], (2, 2))
        aim = rotate((ball - cue) / np.hypot(*(ball - cue)), rng.uniform(-25, 25))
        prediction = predict_shot(TABLE, cue, aim, {1: ball})
        cue_path = path_of(prediction, CUE)
        if prediction.ghost_mm is None or len(cue_path) < 3:
            continue
        contact = int(np.argmin(np.hypot(*(cue_path - prediction.ghost_mm).T)))
        object_direction = leg_direction(path_of(prediction, 1), 0)
        cue_after = leg_direction(cue_path, contact)
        assert abs(float(object_direction @ cue_after)) < 1e-9
        checked += 1
    assert checked > 50


def test_the_nearest_ball_on_the_line_is_hit_first() -> None:
    prediction = predict((300.0, 500.0), (1.0, 0.0), b1=(1200.0, 500.0), b2=(800.0, 520.0))

    assert prediction.object_ball == 2


def test_a_ball_just_off_the_line_is_passed() -> None:
    prediction = predict((300.0, 500.0), (1.0, 0.0), b1=(800.0, 500.0 + BALL_DIAMETER_MM + 0.5))

    assert prediction.object_ball is None


def test_cushions_reflect_like_a_mirror_and_the_cue_ball_misses_after_the_last() -> None:
    prediction = predict((500.0, 300.0), (1.0, 1.0))

    points = path_of(prediction, CUE)
    assert kinds(prediction, CUE) == [EventKind.CUSHION] * MAX_CUSHIONS + [EventKind.MISS]
    assert_close(leg_direction(points, 0), np.array([1.0, 1.0]) / math.sqrt(2))
    assert_close(leg_direction(points, 1), np.array([1.0, -1.0]) / math.sqrt(2))
    assert_close(points[1], [500.0 + W - BALL_RADIUS_MM - 300.0, W - BALL_RADIUS_MM])


def test_the_number_of_cushions_is_limited() -> None:
    prediction = predict_shot(TABLE, np.array([500.0, 300.0]), np.array([1.0, 1.0]), {},
                              max_cushions=1)  # fmt: skip

    assert [event.kind for event in prediction.events] == [EventKind.CUSHION, EventKind.MISS]


def test_a_cue_ball_aimed_into_a_corner_pocket_is_potted() -> None:
    prediction = predict((L - 300.0, W - 300.0), (1.0, 1.0))

    assert kinds(prediction, CUE) == [EventKind.POCKET]
    assert prediction.events[0].other == 3
    assert prediction.events[0].confidence == 1.0


@pytest.mark.parametrize(
    ("x", "potted"),
    [(L / 2, True), (L / 2 + 60.0, True), (L / 2 + 70.0, False), (L / 2 - 70.0, False)],
)
def test_a_side_pocket_takes_balls_within_its_mouth(x: float, *, potted: bool) -> None:
    prediction = predict((x, W / 2), (0.0, 1.0))

    first = prediction.events[0]
    assert (first.kind is EventKind.POCKET) == potted
    if potted:
        assert first.other == 4


def test_corner_openings_follow_the_pocket_size() -> None:
    along_rail = L - PocketSizes().corner_opening_mm + 3.0  # inside the opening on y = W

    assert predict((along_rail, W / 2), (0.0, 1.0)).events[0].kind is EventKind.POCKET
    assert predict((along_rail - 6.0, W / 2), (0.0, 1.0)).events[0].kind is EventKind.CUSHION


def test_pockets_are_numbered_counter_clockwise_from_the_origin() -> None:
    assert_close(
        pocket_positions(TABLE),
        np.array([[0, 0], [L / 2, 0], [L, 0], [L, W], [L / 2, W], [0, W]], dtype=np.float64),
    )


def test_an_object_ball_sent_at_a_pocket_is_potted() -> None:
    prediction = predict((L - 400.0, W - 400.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))

    assert kinds(prediction, 1) == [EventKind.POCKET]
    assert prediction.events_of(1)[0].other == 3
    assert prediction.events_of(1)[0].confidence == 1.0


def test_a_path_ends_where_it_reaches_another_ball() -> None:
    offset = BALL_DIAMETER_MM * math.sin(math.radians(30.0))
    prediction = predict(
        (300.0, 300.0), (1.0, 0.0), b1=(700.0, 300.0 + offset), b2=(1100.0, 300.0 + offset + 230.0)
    )

    assert kinds(prediction, 1) == [EventKind.CONTACT]
    assert prediction.events_of(1)[0].other == 2
    assert all(path.ball != 2 for path in prediction.paths)


def test_a_full_hit_keeps_the_cue_ball_at_the_contact() -> None:
    offset = BALL_DIAMETER_MM * FULL_HIT_SIN * 0.5

    prediction = predict((300.0, 300.0), (1.0, 0.0), b1=(700.0, 300.0 + offset))

    assert len(path_of(prediction, CUE)) == 2
    assert kinds(prediction, CUE) == [EventKind.CONTACT]


def test_a_thin_cut_is_uncertain_and_a_full_pot_is_not() -> None:
    thin = predict((300.0, 300.0), (1.0, 0.0), b1=(1000.0, 300.0 + 0.97 * BALL_DIAMETER_MM))
    full = predict((L - 400.0, W - 400.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))

    assert thin.events_of(CUE)[0].kind is EventKind.CONTACT
    assert thin.events_of(CUE)[0].confidence < 0.75
    assert all(event.confidence == 1.0 for event in full.events)


def test_a_long_pot_is_uncertain_because_aim_errors_grow_at_the_object_ball() -> None:
    # 1° of aim turns the object ball by about 10° here, enough to miss the pocket.
    long_pot = predict((L - 700.0, W - 700.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))

    pot = long_pot.events_of(1)[0]
    assert pot.kind is EventKind.POCKET
    assert pot.confidence < 0.75


def test_a_zero_aim_is_rejected() -> None:
    with pytest.raises(ValueError, match="aim"):
        predict((300.0, 300.0), (0.0, 0.0))


def test_a_cue_ball_touching_the_object_ball_hits_it_at_once() -> None:
    prediction = predict((300.0, 300.0), (1.0, 0.0), b1=(300.0 + BALL_DIAMETER_MM - 1.0, 300.0))

    assert prediction.object_ball == 1
    assert_close(prediction.ghost_mm, [300.0, 300.0])
