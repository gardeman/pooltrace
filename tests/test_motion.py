"""Motion streaks, blurred balls and hidden balls (ADR-0008)."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.balls import Ball
from pooltrace.motion import Streak, StreakFinder, merge_blurred
from pooltrace.shot import Phase, ShotFollower
from pooltrace.table import BALL_DIAMETER_MM, STANDARD_SIZES
from pooltrace.tracking import (
    MAX_MISSED_FRAMES,
    BallFollower,
    BallTracker,
    TableState,
    TrackedBall,
)
from tests.synthetic import CUE_STYLE, OBJECT_STYLES, angled_camera, hd_intrinsics, render_table

if TYPE_CHECKING:
    from pooltrace.types import FloatArray, Image

SIZE = STANDARD_SIZES[0]
L, W = SIZE.length_mm, SIZE.width_mm
CAMERA = angled_camera(L, W, 1700.0, 400.0, intrinsics=hd_intrinsics())
FPS = 30.0
EXPOSURE_S = 1 / 60
OTHERS = np.array([[1500.0, 300.0], [1200.0, 750.0]])
STYLES = [CUE_STYLE, OBJECT_STYLES[2], OBJECT_STYLES[5]]


@pytest.fixture(scope="module")
def calibration() -> calib.Calibration:
    corners = CAMERA.project(np.array([[0, 0], [L, 0], [L, W], [0, W]], dtype=np.float64))
    return calib.build_calibration(corners, CAMERA.intrinsics, SIZE, calib.CornerSource.MANUAL)


def rolling(t: float, speed: float) -> FloatArray:
    """The cue ball rests until 1 s, then rolls at ``speed`` mm/s."""
    x = 300.0 + speed * max(0.0, t - 1.0)
    return np.array([x, 450.0 + 0.3 * (x - 300.0)])


@cache
def resting_frame() -> Image:
    return render_table(
        CAMERA, L, W, np.vstack([[rolling(0.0, 0.0)], OTHERS]), styles=STYLES, cushions=True
    )


def blurred_frame(t: float, speed: float, seed: int) -> Image:
    """A frame with the cue ball smeared over the exposure (sub-frames averaged)."""
    if t < 1.0:
        return resting_frame()
    subs = [rolling(t - EXPOSURE_S / 2 + EXPOSURE_S * k / 4, speed) for k in range(5)]
    renders = [
        render_table(
            CAMERA, L, W, np.vstack([[p], OTHERS]), styles=STYLES, cushions=True, seed=seed
        )
        for p in subs
    ]
    return np.asarray(np.mean(renders, axis=0), dtype=np.uint8)


def test_a_ball_blurred_at_4_m_s_keeps_one_track_without_a_duplicate(
    calibration: calib.Calibration,
) -> None:
    follower = BallFollower(calibration)
    ids: set[int] = set()
    for index in range(int(1.25 * FPS)):
        t = index / FPS
        state = follower.update(blurred_frame(t, 4000.0, index), t)
        if t < 1.0 + 1 / FPS:
            continue
        truth = rolling(t, 4000.0)
        near = [b for b in state.balls if np.hypot(*(b.position_mm - truth)) < 2 * BALL_DIAMETER_MM]
        assert len(near) == 1, (t, [(b.id, b.position_mm) for b in near])
        assert np.hypot(*(near[0].position_mm - truth)) < 20.0
        ids.add(near[0].id)
    assert len(ids) == 1


def test_streaks_are_found_at_a_blurred_balls_centre_and_not_at_settled_spots(
    calibration: calib.Calibration,
) -> None:
    follower = BallFollower(calibration)
    for index in range(int(FPS)):  # settle with the ball at rest
        follower.update(blurred_frame(index / FPS, 4000.0, index), index / FPS)
    t = 1.1
    view = follower.detector.ball_plane_view(blurred_frame(t, 4000.0, 99))

    streaks = follower.streaks.streaks(view)

    blurred = [s for s in streaks if s.blurred]
    assert len(blurred) == 1
    assert np.hypot(*(blurred[0].centre_mm - rolling(t, 4000.0))) < 10.0
    # The vacated spot at (300, 450) is not reported.
    assert all(np.hypot(*(s.centre_mm - [300.0, 450.0])) > BALL_DIAMETER_MM for s in streaks)


def test_thin_and_wide_blobs_are_not_streaks() -> None:
    px_per_mm = 0.5
    off_bed = np.zeros((495, 990), dtype=bool)
    background = np.full((495, 990, 3), 90, dtype=np.uint8)
    finder = StreakFinder(px_per_mm, off_bed)
    finder.set_background(background, [])
    view = background.copy()
    cv2.line(view, (100, 100), (300, 160), (220, 220, 220), 6)  # a cue: 12 mm wide
    cv2.rectangle(view, (500, 200), (600, 300), (220, 220, 220), -1)  # an arm: 200 mm wide
    cv2.ellipse(view, (800, 300), (40, 14), 20, 0, 360, (220, 220, 220), -1)  # a streak

    streaks = finder.streaks(view)

    assert len(streaks) == 1
    assert np.hypot(*(streaks[0].centre_mm - [1600.0, 600.0])) < 3.0
    assert streaks[0].blurred


def ball(x: float, y: float, *, cue: bool = False) -> Ball:
    return Ball(np.array([x, y]), is_cue=cue, fill=0.9, ring_cloth=0.9)


def test_two_detections_on_a_blurred_streak_become_one_ball() -> None:
    streak = Streak(np.array([500.0, 500.0]), np.array([1.0, 0.0]), 140.0, 57.0)
    pair = [ball(465.0, 500.0, cue=True), ball(535.0, 502.0), ball(900.0, 500.0)]

    merged = merge_blurred(pair, [streak])

    assert len(merged) == 2
    joined = next(b for b in merged if b.position_mm[0] < 700)
    np.testing.assert_allclose(joined.position_mm, [500.0, 500.0])
    assert joined.is_cue
    # One detection on a streak (the cue moving behind a ball) is left alone.
    assert merge_blurred(pair[:1], [streak]) == pair[:1]


def test_a_hidden_resting_ball_is_not_taken_over_by_a_far_detection() -> None:
    tracker = BallTracker()
    for index in range(5):
        tracks = tracker.update([ball(500.0, 500.0), ball(900.0, 500.0)], index / FPS)
    hidden_id = next(t.id for t in tracks if t.position_mm[0] > 700)
    tracker.update([ball(500.0, 500.0)], 5 / FPS)  # the second ball is hidden

    for index in range(6, 9):  # something appears 150 mm away
        tracks = tracker.update([ball(500.0, 500.0), ball(1050.0, 500.0)], index / FPS)

    hidden = next(t for t in tracks if t.id == hidden_id)
    np.testing.assert_allclose(hidden.position_mm, [900.0, 500.0], atol=1.0)
    assert not hidden.visible
    assert any(t.id != hidden_id and t.position_mm[0] > 1000 for t in tracks)
    for index in range(9, 10 + MAX_MISSED_FRAMES):
        tracks = tracker.update([ball(500.0, 500.0), ball(1050.0, 500.0)], index / FPS)
    assert hidden_id not in {t.id for t in tracks}


def test_the_cue_ball_hidden_by_the_tip_is_still_followed_when_struck() -> None:
    tracker = BallTracker()
    for index in range(5):
        tracks = tracker.update([ball(500.0, 500.0, cue=True)], index / FPS)
    cue_id = tracks[0].id
    tracker.update([], 5 / FPS)  # the tip hides it for a frame

    tracks = tracker.update([ball(650.0, 500.0, cue=True)], 6 / FPS)

    assert [t.id for t in tracks] == [cue_id]
    assert tracks[0].visible


def test_an_established_track_keeps_a_ball_that_was_detected_twice() -> None:
    tracker = BallTracker()
    for index in range(5):
        tracker.update([ball(500.0, 500.0, cue=True)], index / FPS)
    # The struck ball is fitted twice for a few frames; the front fit is nearer the
    # new track it starts than the established one.
    for index, x in enumerate((540.0, 640.0, 760.0)):
        tracks = tracker.update([ball(x - 40.0, 500.0), ball(x + 30.0, 500.0)], (5 + index) / FPS)
    tracks = tracker.update([ball(860.0, 500.0)], 8 / FPS)

    follower = min(tracks, key=lambda t: np.hypot(*(t.position_mm - [860.0, 500.0])))
    assert follower.id == 1


def snapshot_state(*, settled: bool, second_at: tuple[float, float]) -> TableState:
    return TableState(
        [
            TrackedBall(1, np.array([400.0, 400.0]), np.zeros(2), is_cue=True, visible=True),
            TrackedBall(2, np.array(second_at), np.zeros(2), is_cue=False, visible=True),
            TrackedBall(3, np.array([900.0, 400.0]), np.zeros(2), is_cue=False, visible=False),
        ],
        settled=settled,
    )


def test_a_ball_seen_on_another_balls_spot_is_a_swap_not_a_shot(
    calibration: calib.Calibration,
) -> None:
    shots = ShotFollower(calibration)
    blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
    shots.update(blank, snapshot_state(settled=True, second_at=(700.0, 600.0)), 0.0)

    swapped = shots.update(blank, snapshot_state(settled=False, second_at=(905.0, 402.0)), 0.1)
    moved = shots.update(blank, snapshot_state(settled=False, second_at=(800.0, 600.0)), 0.2)

    assert swapped.phase is Phase.IDLE
    assert moved.phase is Phase.SHOT
