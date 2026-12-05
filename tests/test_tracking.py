"""Ball tracks with stable IDs, smoothing and the settled state (claims C5, C6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.balls import Ball, BallDetector
from pooltrace.table import BALL_DIAMETER_MM, STANDARD_SIZES
from pooltrace.tracking import (
    CONFIRM_FRAMES,
    MAX_MISSED_FRAMES,
    SETTLE_HOLD_S,
    BallTracker,
    SettleMonitor,
    TrackedBall,
)
from tests.synthetic import CUE_STYLE, OBJECT_STYLES, angled_camera, hd_intrinsics, render_table

if TYPE_CHECKING:
    from pooltrace.types import FloatArray

FPS = 30.0
NOISE_MM = 2.0


def balls_at(positions: FloatArray, cue: int | None = None) -> list[Ball]:
    return [
        Ball(position_mm=np.array(p, dtype=np.float64), is_cue=i == cue, fill=1.0, ring_cloth=1.0)
        for i, p in enumerate(positions)
    ]


def rolling_scene(frames: int, seed: int = 0) -> list[FloatArray]:
    """Per-frame true positions: three resting balls, two rolling in parallel 70 mm apart
    at 2 m/s, one decelerating from 4 m/s to rest, one crossing the table diagonally."""
    rng = np.random.default_rng(seed)
    del rng
    positions = []
    for index in range(frames):
        t = index / FPS
        decelerating = min(t, 1.0)
        distance = 4000 * decelerating - 2000 * decelerating**2  # stops at t = 1 s
        positions.append(
            np.array(
                [
                    [300.0, 300.0],
                    [300.0 + BALL_DIAMETER_MM, 300.0],
                    [1500.0, 800.0],
                    [400.0 + 2000 * t, 600.0],
                    [400.0 + 2000 * t, 670.0],
                    [200.0 + distance, 150.0],
                    [1800.0 - 1200 * t, 900.0 - 600 * t],
                ]
            )
        )
    return positions


def track_sequence(
    truths: list[FloatArray], seed: int = 0, fps: float = FPS
) -> list[list[TrackedBall]]:
    rng = np.random.default_rng(seed)
    tracker = BallTracker()
    out = []
    for index, truth in enumerate(truths):
        noisy = truth + rng.normal(0.0, NOISE_MM, truth.shape)
        out.append(tracker.update(balls_at(noisy), index / fps))
    return out


def ids_per_ball(truths: list[FloatArray], tracked: list[list[TrackedBall]]) -> list[set[int]]:
    """For each true ball, the set of track IDs nearest to it once tracks are reported."""
    ids: list[set[int]] = [set() for _ in truths[0]]
    for truth, tracks in zip(truths[CONFIRM_FRAMES:], tracked[CONFIRM_FRAMES:], strict=True):
        positions = np.array([track.position_mm for track in tracks])
        for ball, point in enumerate(truth):
            nearest = int(np.argmin(np.hypot(*(positions - point).T)))
            ids[ball].add(tracks[nearest].id)
    return ids


def test_each_ball_keeps_one_id_while_moving() -> None:
    truths = rolling_scene(45)

    tracked = track_sequence(truths)

    ids = ids_per_ball(truths, tracked)
    assert all(len(ball_ids) == 1 for ball_ids in ids), ids
    assert len(set().union(*ids)) == len(truths[0])
    assert all(len(tracks) == len(truths[0]) for tracks in tracked[CONFIRM_FRAMES:])


def test_ids_survive_a_low_detection_rate() -> None:
    fps = 7.0
    truths = [
        np.array([[300.0, 300.0], [400.0 + 1500 * i / fps, 600.0], [400.0 + 1500 * i / fps, 670.0]])
        for i in range(12)
    ]

    tracked = track_sequence(truths, fps=fps)

    assert all(len(ball_ids) == 1 for ball_ids in ids_per_ball(truths, tracked))


def test_smoothing_reduces_the_jitter_of_a_resting_ball() -> None:
    rng = np.random.default_rng(3)
    tracker = BallTracker()
    raw, smoothed = [], []
    for index in range(150):
        detection = np.array([1000.0, 500.0]) + rng.normal(0.0, NOISE_MM, 2)
        tracks = tracker.update(balls_at(detection[None]), index / FPS)
        raw.append(detection)
        if tracks:
            smoothed.append(tracks[0].position_mm)

    raw_spread = float(np.std(np.array(raw[30:]), axis=0).mean())
    smoothed_spread = float(np.std(np.array(smoothed[30:]), axis=0).mean())
    assert smoothed_spread < 0.8 * raw_spread


def test_a_briefly_hidden_ball_keeps_its_id_and_a_lost_one_is_dropped() -> None:
    tracker = BallTracker()
    still = np.array([[500.0, 500.0], [900.0, 500.0]])
    for index in range(10):
        tracks = tracker.update(balls_at(still), index / FPS)
    first_ids = {track.id for track in tracks}
    for index in range(10, 15):  # the second ball is hidden for five frames
        tracks = tracker.update(balls_at(still[:1]), index / FPS)
        assert {track.id for track in tracks} == first_ids
        assert not next(t for t in tracks if t.position_mm[0] > 700).visible
    tracks = tracker.update(balls_at(still), 15 / FPS)
    assert {track.id for track in tracks} == first_ids
    for index in range(16, 17 + MAX_MISSED_FRAMES):  # now it is gone for good
        tracks = tracker.update(balls_at(still[:1]), index / FPS)
    assert len(tracks) == 1


def test_a_new_ball_is_reported_once_confirmed() -> None:
    tracker = BallTracker()
    reported = [
        len(tracker.update(balls_at(np.array([[500.0, 500.0]])), index / FPS)) for index in range(5)
    ]
    assert reported == [0] * (CONFIRM_FRAMES - 1) + [1] * (5 - CONFIRM_FRAMES + 1)


def test_a_track_is_the_cue_ball_when_most_detections_were() -> None:
    tracker = BallTracker()
    for index in range(10):
        cue = 0 if index != 4 else None  # one frame misclassified
        tracks = tracker.update(
            balls_at(np.array([[500.0, 500.0], [900.0, 500.0]]), cue), index / FPS
        )
    cue_tracks = [track for track in tracks if track.is_cue]
    assert len(cue_tracks) == 1
    assert cue_tracks[0].position_mm[0] < 700


def settled_over(truths: list[FloatArray], fps: float = FPS, seed: int = 0) -> list[bool]:
    monitor = SettleMonitor()
    tracked = track_sequence(truths, seed=seed, fps=fps)
    return [monitor.update(tracks, index / fps) for index, tracks in enumerate(tracked)]


def test_the_table_settles_only_after_the_balls_stop() -> None:
    rolling_until = 1.0
    truths = []
    for index in range(int(2.5 * FPS)):
        t = min(index / FPS, rolling_until)
        travelled = 3000 * t - 1500 * t**2  # 3 m/s decelerating to rest at 1 s
        truths.append(np.array([[300.0, 300.0], [500.0 + travelled, 600.0]]))

    settled = settled_over(truths)

    times = np.arange(len(settled)) / FPS
    assert not any(s for s, t in zip(settled, times, strict=True) if 0.05 < t < rolling_until)
    assert all(
        s for s, t in zip(settled, times, strict=True) if t > rolling_until + SETTLE_HOLD_S + 0.2
    )


def test_a_resting_table_is_settled_and_a_new_ball_unsettles_it() -> None:
    still = np.array([[300.0, 300.0], [900.0, 500.0]])
    truths = [still] * 30 + [np.vstack([still, [[1500.0, 700.0]]])] * 30

    settled = settled_over(truths)

    assert all(settled[20:30])
    assert not any(settled[30 + CONFIRM_FRAMES : 30 + CONFIRM_FRAMES + 10])
    assert settled[-1]


@pytest.mark.parametrize("cue_index", [0])
def test_rendered_frames_track_a_rolling_ball_past_a_cluster(cue_index: int) -> None:
    size = STANDARD_SIZES[0]
    camera = angled_camera(size.length_mm, size.width_mm, 1700.0, 400.0, intrinsics=hd_intrinsics())
    corners = camera.project(
        np.array(
            [[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]],
            float,
        )
    )
    calibration = calib.build_calibration(
        corners, camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    detector = BallDetector(calibration)
    tracker = BallTracker()
    monitor = SettleMonitor()
    cluster = np.array([[1000.0, 400.0], [1000.0 + BALL_DIAMETER_MM, 400.0]])
    ids_of_cue: set[int] = set()
    states = []
    for index in range(24):
        t = index / FPS
        cue = np.array([[400.0 + 1500.0 * t, 500.0]])  # passes the cluster 100 mm away
        truth = np.vstack([cue, cluster])
        frame = render_table(
            camera,
            size.length_mm,
            size.width_mm,
            truth,
            styles=[CUE_STYLE, OBJECT_STYLES[2], OBJECT_STYLES[10]],
            cushions=True,
            seed=index,
        )
        tracks = tracker.update(detector.detect(frame), t)
        states.append(monitor.update(tracks, t))
        if index >= CONFIRM_FRAMES:
            assert len(tracks) == len(truth)
            cue_tracks = [track for track in tracks if track.is_cue]
            assert len(cue_tracks) == 1
            ids_of_cue.add(cue_tracks[0].id)
    del cue_index
    assert len(ids_of_cue) == 1
    assert not any(states)
