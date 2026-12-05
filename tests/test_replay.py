"""Replaying clips and scoring shots against labels (ADR-0008)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.profile import default_profile
from pooltrace.replay import (
    FrameRecord,
    Labels,
    ShotLabel,
    compare_physics,
    format_physics,
    format_report,
    load_labels,
    replay,
    score_clip,
    shot_starts,
)
from pooltrace.shot import Phase
from pooltrace.simulation import ShotSettings, Simulator
from pooltrace.table import STANDARD_SIZES
from tests.synthetic import (
    CUE_STYLE,
    OBJECT_STYLES,
    CueStick,
    angled_camera,
    hd_intrinsics,
    render_table,
)

DATA = Path(__file__).parent / "data"
CLIP = "clip.mp4"


def test_the_clips_labels_load() -> None:
    labels = load_labels(DATA / "m1-shots.json")

    assert len(labels.shots) == 8
    assert labels.assumed_fov_deg == 70.0
    assert labels.table == "7ft"
    assert {shot.clip for shot in labels.shots} == {
        "break.mp4", "shot1.mp4", "shot2.mp4", "shot3.mp4", "shot4.mp4",
    }  # fmt: skip
    assert labels.no_shot == [("shot1.mp4", 19.1)]
    assert all(shot.cue_travel_deg is not None for shot in labels.shots)


BASE = ShotLabel(
    clip=CLIP,
    stroke_s=2.0,
    cue_ball_mm=np.array([500.0, 500.0]),
    cue_travel_deg=10.0,
    first_contact_mm=np.array([900.0, 570.0]),
    contact_s=2.2,
    object_deg=20.0,
)


def label(first_contact_mm: np.ndarray | None = None) -> Labels:
    shot = BASE if first_contact_mm is None else replace(BASE, first_contact_mm=first_contact_mm)
    return Labels([shot], [], 70.0, "7ft")


def records(*, shot_at: float = 2.03, extra_shot: float | None = None,
            follow: bool = True) -> list[FrameRecord]:  # fmt: skip
    """A clip at 10 fps: aiming until the shot phase, which lasts 1 s."""
    out = []
    for index in range(50):
        t = index / 10
        in_shot = shot_at <= t < shot_at + 1.0 or (
            extra_shot is not None and extra_shot <= t < extra_shot + 1.0
        )
        cue_mm = np.array([500.0, 500.0])
        if follow and t >= 2.0:
            cue_mm = cue_mm + np.array([2000.0, 350.0]) * (t - 2.0)
        if in_shot:
            out.append(FrameRecord(t, Phase.SHOT, 0.05, cue_id=1, cue_mm=cue_mm))
        else:
            out.append(
                FrameRecord(
                    t,
                    Phase.AIMING,
                    0.04,
                    aim_deg=11.5,
                    locked=True,
                    object_ball=7,
                    object_mm=np.array([905.0, 575.0]),
                    object_deg=17.0,
                    cue_id=1,
                    cue_mm=cue_mm,
                    elevation_deg=9.0,
                )
            )
    return out


def test_a_shot_is_scored_against_its_label() -> None:
    score = score_clip(CLIP, records(), label())

    shot = score.shots[0]
    assert shot.shot_start_s == pytest.approx(2.1)
    assert shot.aim_error_deg == pytest.approx(1.5)
    assert shot.aim_locked
    assert shot.elevation_deg == 9.0
    assert shot.contact_correct
    assert shot.object_error_deg == pytest.approx(-3.0)
    assert shot.cue_track_kept
    assert score.false_shot_starts == []
    assert score.frame_ms[0] == pytest.approx(40.0)


def test_wrong_contacts_lost_tracks_and_false_shots_are_reported() -> None:
    far = label(first_contact_mm=np.array([1200.0, 300.0]))

    score = score_clip(CLIP, records(extra_shot=4.0, follow=False), far)

    shot = score.shots[0]
    assert shot.contact_correct is False
    assert shot.object_error_deg is None
    assert shot.cue_track_kept is False
    assert score.false_shot_starts == [4.0]
    report = format_report([score])
    assert "first contact WRONG" in report
    assert "cue track LOST" in report
    assert "FALSE shot phase at 4.00 s" in report
    assert "false shot phases 1" in report


def test_a_stroke_without_a_shot_phase_or_aim_is_reported() -> None:
    quiet = [FrameRecord(i / 10, Phase.IDLE, 0.03) for i in range(40)]

    score = score_clip(CLIP, quiet, label())

    assert score.shots[0].shot_start_s is None
    assert score.shots[0].aim_error_deg is None
    assert "no shot phase; no cue aim" in format_report([score])
    assert shot_starts(quiet) == []


def test_the_pipeline_is_replayed_on_rendered_frames() -> None:
    size = STANDARD_SIZES[0]
    length, width = size.length_mm, size.width_mm
    camera = angled_camera(length, width, 1700.0, 400.0, intrinsics=hd_intrinsics())
    corners = camera.project(
        np.array([[0, 0], [length, 0], [length, width], [0, width]], dtype=np.float64)
    )
    calibration = calib.build_calibration(
        corners, camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    cue, target = (600.0, 400.0), (1300.0, 450.0)
    styles = [CUE_STYLE, OBJECT_STYLES[4]]
    fps = 10.0
    frames = []
    for index in range(30):  # settle, then aim at the object ball, then strike
        t = index / fps
        if t < 2.0:
            position, stick = cue, (CueStick(cue, 4.1) if t >= 1.0 else None)
        else:
            position, stick = (cue[0] + 1500.0 * (t - 2.0), cue[1] + 105.0 * (t - 2.0)), None
        frames.append(
            render_table(
                camera,
                length,
                width,
                np.array([position, target]),
                styles=styles,
                cushions=True,
                cue=stick,
                seed=index,
            )
        )
    shot = ShotLabel(CLIP, 2.0, np.array(cue), 4.0, np.array(target), None, None)

    found = replay(frames, calibration, fps, elevation_deg=10.0)
    score = score_clip(CLIP, found, Labels([shot], [], 70.0, "7ft"))

    assert len(found) == len(frames)
    assert score.shots[0].shot_start_s is not None
    assert abs(score.shots[0].shot_start_s - 2.0) <= 0.2
    assert score.shots[0].aim_error_deg is not None
    assert abs(score.shots[0].aim_error_deg) < 0.5
    assert score.shots[0].contact_correct


def test_the_physical_model_is_compared_with_a_tracked_shot() -> None:
    simulator = Simulator(default_profile())
    cue, ball = np.array([500.0, 495.0]), np.array([1000.0, 495.0])
    settings = ShotSettings(1500.0)
    expected = simulator.predict(cue, ball - cue, {1: ball}, settings, cue_id=0)
    stop = next(e.position_mm for e in expected.events if e.ball == 0 and e.kind.value == "stop")
    before = ((0, cue, True), (1, ball, False))
    after = ((0, stop + np.array([30.0, 40.0]), True), (1, np.array([1700.0, 495.0]), False))
    records = [FrameRecord(i / 10, Phase.IDLE, 0.04, cue_id=0, cue_mm=cue, settled=before)
               for i in range(10)]  # fmt: skip
    for i in range(10, 14):  # rolling at 1.5 m/s along +x until the contact
        moved = cue + np.array([1500.0 * (i / 10 - 1.0), 0.0])
        records.append(FrameRecord(i / 10, Phase.SHOT, 0.04, cue_id=0, cue_mm=moved))
    for i in range(14, 17):  # the object ball runs on along the line
        seen = ((1, ball + np.array([300.0 * (i - 13), 2.0])),)
        records.append(FrameRecord(i / 10, Phase.SHOT, 0.04, cue_id=0, seen=seen))
    records += [FrameRecord(i / 10, Phase.IDLE, 0.04, cue_id=0, cue_mm=after[0][1], settled=after)
                for i in range(30, 35)]  # fmt: skip
    shot = replace(BASE, stroke_s=1.0, cue_ball_mm=cue, cue_travel_deg=0.0,
                   first_contact_mm=ball, contact_s=1.3)  # fmt: skip

    scores = compare_physics(CLIP, records, Labels([shot], [], 70.0, "7ft"), simulator)

    assert len(scores) == 1
    score = scores[0]
    assert score.speed_mm_s == pytest.approx(1500.0, rel=0.01)
    assert score.path_error_mm is not None
    assert score.path_error_mm < 1.0
    assert score.stop_error_mm == pytest.approx(50.0, abs=2.0)
    object_stop = next(
        e.position_mm for e in expected.events if e.ball == 1 and e.kind.value == "stop"
    )
    assert score.object_path_error_mm == pytest.approx(2.0, abs=0.5)
    assert score.object_stop_error_mm == pytest.approx(abs(1700.0 - object_stop[0]), abs=1.0)
    report = format_physics(scores)
    assert "cue-ball stop error 50 mm" in report
    assert "first object ball: path error 2 mm" in report
