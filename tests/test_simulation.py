"""Shot prediction with pooltool (ADR-0009)."""

from __future__ import annotations

import numpy as np
import pytest

from pooltrace.aim import ManualAim
from pooltrace.physics import EventKind, ShotPrediction, predict_shot
from pooltrace.profile import default_profile
from pooltrace.shot import Phase, ShotView, shot_overlay
from pooltrace.simulation import (
    PhysicalPredictor,
    ShotSettings,
    Simulator,
    from_pooltool,
    pooltool_angle,
    to_pooltool,
)
from pooltrace.table import BALL_DIAMETER_MM, size_by_name
from pooltrace.tracking import TrackedBall

TABLE = size_by_name("7ft")
L, W = TABLE.length_mm, TABLE.width_mm
CUE = 0


@pytest.fixture(scope="module")
def simulator() -> Simulator:
    simulator = Simulator(default_profile())
    simulator.warm_up()
    return simulator


def stop_of(prediction: ShotPrediction, ball: int) -> np.ndarray:
    return next(
        e.position_mm for e in prediction.events if e.ball == ball and e.kind is EventKind.STOP
    )


def test_points_and_directions_swap_axes_with_pooltool() -> None:
    point = np.array([1500.0, 300.0])

    assert to_pooltool(point) == pytest.approx((0.3, 1.5))
    np.testing.assert_allclose(from_pooltool(np.array([0.3, 1.5, 0.0])), point)
    assert pooltool_angle(np.array([1.0, 0.0])) == pytest.approx(90.0)
    assert pooltool_angle(np.array([0.0, 1.0])) == pytest.approx(0.0)
    assert pooltool_angle(np.array([-1.0, 0.0])) == pytest.approx(270.0)


def test_a_straight_shot_sends_the_object_ball_along_the_line(simulator: Simulator) -> None:
    cue, ball = np.array([500.0, 495.0]), np.array([1000.0, 495.0])

    prediction = simulator.predict(cue, ball - cue, {1: ball}, ShotSettings(1500.0), cue_id=CUE)

    assert prediction.object_ball == 1
    assert prediction.ghost_mm is not None
    np.testing.assert_allclose(prediction.ghost_mm, [1000.0 - BALL_DIAMETER_MM, 495.0], atol=1.0)
    object_path = next(p.points_mm for p in prediction.paths if p.ball == 1)
    assert np.max(np.abs(object_path[:, 1] - 495.0)) < 1.0
    assert stop_of(prediction, 1)[0] > 1000.0


def test_follow_runs_on_and_draw_comes_back(simulator: Simulator) -> None:
    cue, ball = np.array([700.0, 495.0]), np.array([900.0, 495.0])
    shot = {name: ShotSettings(3000.0, follow=follow) for name, follow in
            (("follow", 0.4), ("centre", 0.0), ("draw", -0.4))}  # fmt: skip

    stops = {
        name: stop_of(simulator.predict(cue, ball - cue, {1: ball}, settings, cue_id=CUE), CUE)[0]
        for name, settings in shot.items()
    }

    ghost_x = 900.0 - BALL_DIAMETER_MM
    assert stops["follow"] > stops["centre"] > stops["draw"]
    assert stops["follow"] > ghost_x + 100.0
    assert stops["draw"] < ghost_x - 50.0


def test_side_spin_changes_the_cue_balls_path_after_a_cushion(simulator: Simulator) -> None:
    cue = np.array([1000.0, 500.0])
    aim = np.array([0.4, 1.0])

    left = simulator.predict(cue, aim, {}, ShotSettings(2000.0, side=-0.4), cue_id=CUE)
    right = simulator.predict(cue, aim, {}, ShotSettings(2000.0, side=0.4), cue_id=CUE)

    assert np.hypot(*(stop_of(left, CUE) - stop_of(right, CUE))) > 50.0


@pytest.mark.parametrize(
    ("cue", "aim", "pocket"),
    [((L - 300.0, W - 300.0), (1.0, 1.0), 3), ((L / 2, W / 2), (0.0, 1.0), 4),
     ((300.0, 300.0), (-1.0, -1.0), 0)],
)  # fmt: skip
def test_a_ball_sent_at_a_pocket_is_potted_in_that_pocket(
    simulator: Simulator, cue: tuple[float, float], aim: tuple[float, float], pocket: int
) -> None:
    prediction = simulator.predict(np.array(cue), np.array(aim), {}, ShotSettings(2000.0))

    pots = [e for e in prediction.events if e.kind is EventKind.POCKET]
    assert [(e.ball, e.other) for e in pots] == [(CUE, pocket)]
    assert not any(e.kind is EventKind.STOP for e in prediction.events)


def test_a_cue_ball_that_touches_nothing_misses_and_stops(simulator: Simulator) -> None:
    prediction = simulator.predict(
        np.array([500.0, 400.0]), np.array([1.0, 0.1]), {}, ShotSettings(1200.0)
    )

    kinds = [e.kind for e in prediction.events]
    assert EventKind.STOP in kinds
    assert kinds[-1] is EventKind.MISS
    assert prediction.object_ball is None


def test_slow_stun_shots_hit_the_same_first_ball_as_the_geometric_model(
    simulator: Simulator,
) -> None:
    rng = np.random.default_rng(5)
    compared = 0
    for _ in range(40):
        points = rng.uniform([100.0, 100.0], [L - 100.0, W - 100.0], (6, 2))
        if min(np.hypot(*(a - b)) for i, a in enumerate(points) for b in points[i + 1 :]) < 70:
            continue
        cue, others = points[0], dict(enumerate(points[1:], start=1))
        target = others[1]
        aim = target - cue + rng.uniform(-20.0, 20.0, 2)
        geometric = predict_shot(TABLE, cue, aim, others, cue_id=CUE)
        first = geometric.events_of(CUE)[0]
        if first.kind is not EventKind.CONTACT:
            continue  # only shots whose first event is a ball, before any cushion
        physical = simulator.predict(cue, aim, others, ShotSettings(800.0), cue_id=CUE)
        assert physical.object_ball == geometric.object_ball
        compared += 1
    assert compared >= 20


def test_every_event_carries_the_first_contacts_aim_confidence(simulator: Simulator) -> None:
    thin = simulator.predict(
        np.array([300.0, 300.0]), np.array([1.0, 0.0]),
        {1: np.array([1000.0, 300.0 + 0.97 * BALL_DIAMETER_MM])}, ShotSettings(1500.0),
    )  # fmt: skip

    assert thin.object_ball == 1
    assert {round(e.confidence, 3) for e in thin.events} == {round(thin.events[0].confidence, 3)}
    assert thin.events[0].confidence < 0.75


def test_settings_describe_themselves() -> None:
    assert ShotSettings().describe() == "1.50 m/s, centre"
    assert ShotSettings(2500.0, follow=-0.3, side=0.2).describe() == "2.50 m/s, draw 0.3, right 0.2"


def test_keys_change_the_shot_settings_within_their_limits(simulator: Simulator) -> None:
    predictor = PhysicalPredictor(simulator)

    assert predictor.handle_key(ord("]"))
    assert predictor.handle_key(ord("w"))
    assert predictor.handle_key(ord("w"))
    assert predictor.handle_key(ord("a"))
    assert predictor.settings == ShotSettings(1750.0, follow=0.2, side=-0.1)
    assert not predictor.handle_key(ord("q"))
    for _ in range(40):
        predictor.handle_key(ord("x"))
        predictor.handle_key(ord("["))
    assert predictor.settings.follow == -0.5
    assert predictor.settings.speed_mm_s == 500.0
    assert predictor.handle_key(ord("r"))
    assert (predictor.settings.follow, predictor.settings.side) == (0.0, 0.0)


def test_a_held_aim_is_not_simulated_again_but_a_change_is(simulator: Simulator) -> None:
    predictor = PhysicalPredictor(simulator)
    cue, ball = np.array([700.0, 495.0]), np.array([900.0, 495.0])
    aim = ball - cue

    first = predictor(cue, aim, {1: ball}, CUE)
    jittered = predictor(cue + 0.3, aim + np.array([0.0, 0.05]), {1: ball + 0.4}, CUE)
    predictor.handle_key(ord("x"))
    drawn = predictor(cue, aim, {1: ball}, CUE)

    assert jittered is first
    assert predictor.simulations == 2
    assert stop_of(drawn, CUE)[0] < stop_of(first, CUE)[0]


def test_the_summary_line_names_the_shot_settings(simulator: Simulator) -> None:
    predictor = PhysicalPredictor(simulator, ShotSettings(2000.0, follow=0.3))
    snapshot = [
        TrackedBall(1, np.array([700.0, 495.0]), np.zeros(2), is_cue=True, visible=True),
        TrackedBall(2, np.array([1000.0, 495.0]), np.zeros(2), is_cue=False, visible=True),
    ]
    mouse = ManualAim()
    mouse.press(np.array([1500.0, 495.0]))

    overlay = shot_overlay(ShotView(Phase.IDLE, snapshot, None), mouse, TABLE, predictor)

    assert overlay.text == "mouse aim: hits 2 (100%) [2.00 m/s, follow 0.3]"
    assert overlay.prediction is not None
    assert any(e.kind is EventKind.STOP for e in overlay.prediction.events)
