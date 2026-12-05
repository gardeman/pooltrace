"""Finding the cue at the cue ball and the aim from it (ADR-0007)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.cue import (
    LOCK_SPREAD_DEG,
    SMOOTHING_S,
    AimSmoother,
    CueDetector,
    CueSighting,
)
from pooltrace.table import STANDARD_SIZES
from tests.synthetic import (
    CUE_STYLE,
    OBJECT_STYLES,
    CueStick,
    angled_camera,
    hd_intrinsics,
    render_table,
)

SIZE = STANDARD_SIZES[0]
L, W = SIZE.length_mm, SIZE.width_mm
CAMERA = angled_camera(L, W, 1700.0, 400.0, intrinsics=hd_intrinsics())


@pytest.fixture(scope="module")
def calibration() -> calib.Calibration:
    corners = CAMERA.project(np.array([[0, 0], [L, 0], [L, W], [0, W]], dtype=np.float64))
    return calib.build_calibration(corners, CAMERA.intrinsics, SIZE, calib.CornerSource.MANUAL)


def scene(ball: tuple[float, float], cue: CueStick | None, seed: int = 0) -> np.ndarray:
    balls = np.array([ball, [1300.0, 450.0]])
    return render_table(
        CAMERA, L, W, balls, styles=[CUE_STYLE, OBJECT_STYLES[3]], cushions=True, cue=cue,
        seed=seed,
    )  # fmt: skip


def bearing(sighting: CueSighting) -> float:
    return math.degrees(math.atan2(sighting.aim[1], sighting.aim[0]))


def angle_error(got: float, want: float) -> float:
    return abs((got - want + 180.0) % 360.0 - 180.0)


@pytest.mark.parametrize("ball", [(450.0, 250.0), (1000.0, 500.0), (1550.0, 800.0)])
@pytest.mark.parametrize("aim", [10.0, 100.0, 215.0, 300.0])
@pytest.mark.parametrize("elevation", [4.0, 12.0])
def test_the_aim_is_recovered_when_the_elevation_is_known(
    calibration: calib.Calibration, ball: tuple[float, float], aim: float, elevation: float
) -> None:
    frame = scene(ball, CueStick(ball, aim, elevation_deg=elevation, shadow=True))

    sighting = CueDetector(calibration, elevation_deg=elevation).detect(frame, np.array(ball))

    assert sighting is not None
    assert angle_error(bearing(sighting), aim) < 0.3


def test_a_wrong_elevation_turns_the_aim_by_what_the_geometry_says(
    calibration: calib.Calibration,
) -> None:
    ball, aim = (1550.0, 800.0), 10.0  # far side, aim across the line to the camera's nadir
    frame = scene(ball, CueStick(ball, aim, elevation_deg=15.0))
    # Error ~ (distance from the nadir across the aim / camera height) x (tan e - tan e').
    offset = np.array(ball) - CAMERA.centre[:2]
    direction = np.array([math.cos(math.radians(aim)), math.sin(math.radians(aim))])
    across = abs(offset[0] * direction[1] - offset[1] * direction[0])
    height = CAMERA.height_mm - 28.6
    expected = math.degrees(
        across / height * (math.tan(math.radians(15.0)) - math.tan(math.radians(10.0)))
    )

    sighting = CueDetector(calibration, elevation_deg=10.0).detect(frame, np.array(ball))

    assert sighting is not None
    error = angle_error(bearing(sighting), aim)
    assert error == pytest.approx(expected, rel=0.35)
    assert error > 1.0


def test_the_sighting_marks_the_shaft_from_the_tip_back(calibration: calib.Calibration) -> None:
    ball = (1000.0, 500.0)
    cue = CueStick(ball, 30.0, gap_mm=25.0)
    sighting = CueDetector(calibration).detect(scene(ball, cue), np.array(ball))

    assert sighting is not None
    tip = CAMERA.project(cue.axis_point(28.6 + 25.0))[0]
    assert np.hypot(*(sighting.tip_px - tip)) < 12.0
    centre = CAMERA.project(np.array([ball[0], ball[1], -28.6]))[0]
    assert (sighting.end_px - centre) @ sighting.line_direction_px > 200.0


def test_nothing_is_found_without_a_cue(calibration: calib.Calibration) -> None:
    ball = (1000.0, 500.0)

    assert CueDetector(calibration).detect(scene(ball, None), np.array(ball)) is None


def test_a_cue_pointing_elsewhere_or_far_from_the_ball_is_ignored(
    calibration: calib.Calibration,
) -> None:
    ball = (1000.0, 500.0)
    elsewhere = CueStick((1000.0, 650.0), 0.0)  # aimed at a point beside the ball
    far_back = CueStick(ball, 30.0, gap_mm=300.0)  # tip 30 cm short of the ball

    detector = CueDetector(calibration)
    assert detector.detect(scene(ball, elsewhere), np.array(ball)) is None
    assert detector.detect(scene(ball, far_back), np.array(ball)) is None


def sighting_at(degrees: float) -> CueSighting:
    angle = math.radians(degrees)
    point = np.zeros(2)
    return CueSighting(np.array([math.cos(angle), math.sin(angle)]), point, point, point, point)


def test_the_smoothed_aim_is_the_median_and_locks_when_steady() -> None:
    smoother = AimSmoother()
    states = [smoother.update(sighting_at(a), i * 0.1) for i, a in enumerate([20.0, 20.2, 35.0])]
    assert states[-1] is not None
    assert not states[-1].locked  # one wild frame spreads the window
    assert math.degrees(math.atan2(states[-1].aim[1], states[-1].aim[0])) == pytest.approx(20.2)

    for i in range(3, 10):
        state = smoother.update(sighting_at(20.0 + 0.1 * (i % 2)), i * 0.1)
    assert state is not None
    assert state.locked


def test_the_lock_needs_agreement_within_the_spread() -> None:
    smoother = AimSmoother()
    for i in range(6):
        state = smoother.update(sighting_at(10.0 + (2.5 * LOCK_SPREAD_DEG) * (i % 2)), i * 0.05)
    assert state is not None
    assert not state.locked


def test_the_aim_expires_without_sightings_and_wraps_around_180_degrees() -> None:
    smoother = AimSmoother()
    for i, a in enumerate([179.8, -179.9, 179.9]):
        state = smoother.update(sighting_at(a), i * 0.05)
    assert state is not None
    assert abs(state.aim[1]) < 0.01
    assert state.aim[0] < 0

    assert smoother.update(None, 0.1 + SMOOTHING_S + 0.01) is None
