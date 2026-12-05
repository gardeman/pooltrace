"""The shot phases and the aim source (ADR-0007)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.aim import ManualAim
from pooltrace.cue import AimSmoother, CueAim, CueSighting
from pooltrace.shot import (
    AIM_HELP,
    CUE_BALL_UNSEEN_FRAMES,
    MOVED_MM,
    Phase,
    ShotFollower,
    ShotView,
    shot_overlay,
)
from pooltrace.table import STANDARD_SIZES
from pooltrace.tracking import TableState, TrackedBall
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
CUE_MM = (600.0, 400.0)
OBJECT_MM = (1300.0, 450.0)
BLANK = np.zeros((1080, 1920, 3), dtype=np.uint8)


@pytest.fixture(scope="module")
def calibration() -> calib.Calibration:
    corners = CAMERA.project(np.array([[0, 0], [L, 0], [L, W], [0, W]], dtype=np.float64))
    return calib.build_calibration(corners, CAMERA.intrinsics, SIZE, calib.CornerSource.MANUAL)


def ball(ball_id: int, at: tuple[float, float], *, is_cue: bool = False,
         visible: bool = True) -> TrackedBall:  # fmt: skip
    return TrackedBall(ball_id, np.array(at), np.zeros(2), is_cue=is_cue, visible=visible)


def table(*, settled: bool, cue_at: tuple[float, float] = CUE_MM, cue_seen: bool = True,
          object_at: tuple[float, float] = OBJECT_MM) -> TableState:  # fmt: skip
    return TableState(
        [ball(1, cue_at, is_cue=True, visible=cue_seen), ball(2, object_at)], settled=settled
    )


def test_it_waits_for_a_settled_table_then_is_idle_without_a_cue(
    calibration: calib.Calibration,
) -> None:
    shots = ShotFollower(calibration)

    assert shots.update(BLANK, table(settled=False), 0.0).phase is Phase.WAITING
    view = shots.update(BLANK, table(settled=True), 0.1)
    assert view.phase is Phase.IDLE
    assert [b.id for b in view.balls] == [1, 2]


def test_hidden_balls_keep_the_snapshot_but_a_moving_ball_starts_a_shot(
    calibration: calib.Calibration,
) -> None:
    shots = ShotFollower(calibration)
    shots.update(BLANK, table(settled=True), 0.0)
    hidden = TableState(
        [ball(1, CUE_MM, is_cue=True), ball(2, OBJECT_MM, visible=False)], settled=False
    )

    assert shots.update(BLANK, hidden, 0.1).phase is Phase.IDLE
    nudged = (OBJECT_MM[0] + MOVED_MM - 5.0, OBJECT_MM[1])
    assert shots.update(BLANK, table(settled=False, object_at=nudged), 0.2).phase is Phase.IDLE
    moved = (OBJECT_MM[0] + MOVED_MM + 5.0, OBJECT_MM[1])
    assert shots.update(BLANK, table(settled=False, object_at=moved), 0.3).phase is Phase.SHOT
    # It stays a shot until the table settles, even if the ball looks back in place.
    assert shots.update(BLANK, table(settled=False), 0.4).phase is Phase.SHOT
    assert shots.update(BLANK, table(settled=True, object_at=moved), 0.5).phase is Phase.IDLE


def test_losing_the_cue_ball_for_a_few_frames_starts_a_shot(
    calibration: calib.Calibration,
) -> None:
    shots = ShotFollower(calibration)
    shots.update(BLANK, table(settled=True), 0.0)
    phases = [
        shots.update(BLANK, table(settled=False, cue_seen=False), 0.1 * (i + 1)).phase
        for i in range(CUE_BALL_UNSEEN_FRAMES)
    ]

    assert phases == [Phase.IDLE] * (CUE_BALL_UNSEEN_FRAMES - 1) + [Phase.SHOT]


def test_a_cue_at_the_cue_ball_aims_and_locks(calibration: calib.Calibration) -> None:
    shots = ShotFollower(calibration)
    styles = [CUE_STYLE, OBJECT_STYLES[4]]
    balls = np.array([CUE_MM, OBJECT_MM])
    aim_deg = 4.0
    cue = CueStick(CUE_MM, aim_deg, elevation_deg=10.0)
    views = []
    for index in range(4):
        frame = render_table(CAMERA, L, W, balls, styles=styles, cushions=True, cue=cue,
                             seed=index)  # fmt: skip
        views.append(shots.update(frame, table(settled=True), 0.1 * index))

    assert all(view.phase is Phase.AIMING for view in views)
    second = views[1].cue_aim
    assert second is not None
    assert not second.locked
    last = views[-1].cue_aim
    assert last is not None
    assert last.locked
    assert math.degrees(math.atan2(last.aim[1], last.aim[0])) == pytest.approx(aim_deg, abs=0.3)
    overlay = shot_overlay(views[-1], ManualAim(), SIZE)
    assert overlay.text.startswith("cue aim, locked: hits 2")
    assert overlay.cue_line_px is not None
    assert not overlay.dimmed


def aiming(*, locked: bool) -> CueAim:
    sighting = CueSighting(np.array([1.0, 0.0]), np.zeros(2), np.zeros(2), np.zeros(2), np.zeros(2))
    smoother = AimSmoother()
    for index in range(3 if locked else 1):
        aim = smoother.update(sighting, 0.05 * index)
    assert aim is not None
    return aim


def snapshot() -> list[TrackedBall]:
    return [ball(1, CUE_MM, is_cue=True), ball(2, OBJECT_MM)]


def test_the_cue_aim_wins_over_the_mouse_and_is_dimmed_until_locked() -> None:
    mouse = ManualAim()
    mouse.press(np.array([600.0, 900.0]))  # straight down, misses the object ball

    unlocked = shot_overlay(ShotView(Phase.AIMING, snapshot(), aiming(locked=False)), mouse, SIZE)
    by_mouse = shot_overlay(ShotView(Phase.IDLE, snapshot(), None), mouse, SIZE)

    assert unlocked.prediction is not None
    assert unlocked.prediction.object_ball == 2  # the cue aims along +x, at ball 2
    assert unlocked.dimmed
    assert unlocked.aim_mm is None
    assert unlocked.text.startswith("cue aim: hits 2")
    assert by_mouse.text.startswith("mouse aim:")
    assert by_mouse.prediction is not None
    assert by_mouse.prediction.object_ball is None


def test_the_overlay_text_says_what_is_going_on() -> None:
    mouse = ManualAim()

    assert shot_overlay(ShotView(Phase.WAITING, [], None), mouse, SIZE).text.startswith("waiting")
    assert shot_overlay(ShotView(Phase.SHOT, [], None), mouse, SIZE).text == "shot in progress"
    assert shot_overlay(ShotView(Phase.IDLE, snapshot(), None), mouse, SIZE).text == AIM_HELP
    no_cue = ShotView(Phase.IDLE, [ball(2, OBJECT_MM)], None)
    assert shot_overlay(no_cue, mouse, SIZE).text == "no cue ball"
