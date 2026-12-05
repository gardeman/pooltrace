"""Frame capture and the live view (M0 claim C10, M1 claim C7, M2 manual aim).

Synthetic video files stand in for the webcam.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.aim import ManualAim
from pooltrace.capture import Camera, CameraError
from pooltrace.live import (
    BALL_COLOUR,
    CUE_COLOUR,
    TOP_DOWN_PX_PER_MM,
    add_shot_overlay,
    render_live_views,
)
from pooltrace.outline import detect_playfield
from pooltrace.pose import table_to_image
from pooltrace.shot import Phase, ShotFollower, shot_overlay
from pooltrace.table import STANDARD_SIZES
from pooltrace.tracking import BallFollower
from tests.synthetic import CUE_STYLE, OBJECT_STYLES, angled_camera, hd_intrinsics, render_table

if TYPE_CHECKING:
    from pathlib import Path

SIZE = STANDARD_SIZES[1]
FRAME_COUNT = 6
GREEN = np.array([0, 255, 0])


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    """A short MJPEG video of the synthetic table."""
    camera = angled_camera(SIZE.length_mm, SIZE.width_mm)
    width, height = camera.intrinsics.image_size
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 10.0, (width, height))
    assert writer.isOpened()
    for seed in range(FRAME_COUNT):
        writer.write(render_table(camera, SIZE.length_mm, SIZE.width_mm, seed=seed))
    writer.release()
    return path


@pytest.fixture
def calibration() -> calib.Calibration:
    camera = angled_camera(SIZE.length_mm, SIZE.width_mm)
    detection = detect_playfield(render_table(camera, SIZE.length_mm, SIZE.width_mm))
    assert detection.corners is not None
    return calib.build_calibration(
        detection.corners, camera.intrinsics, SIZE, calib.CornerSource.AUTO
    )


def test_capture_yields_every_frame_of_a_video_file_then_stops(clip: Path) -> None:
    with Camera(str(clip)) as camera:
        frames = list(camera.frames())
    assert len(frames) == FRAME_COUNT
    for frame in frames:
        assert frame.shape == (720, 1280, 3)
        assert frame.dtype == np.uint8


def test_a_missing_source_raises_a_camera_error(tmp_path: Path) -> None:
    with pytest.raises(CameraError, match="could not open video file"):
        Camera(str(tmp_path / "missing.avi"))


def test_live_views_from_captured_frames(clip: Path, calibration: calib.Calibration) -> None:
    with Camera(str(clip)) as camera:
        first = camera.read()
        drift = calib.check_drift(calibration, first)
        camera_view, top_down_view = render_live_views(first, calibration)

    assert drift.status is calib.DriftStatus.OK
    assert camera_view.shape == first.shape
    # The calibrated outline is drawn in green through each corner.
    for x, y in calibration.image_corners.round().astype(int):
        assert np.array_equal(camera_view[y, x], GREEN)
    assert top_down_view.shape[:2] == (
        round(SIZE.width_mm * TOP_DOWN_PX_PER_MM),
        round(SIZE.length_mm * TOP_DOWN_PX_PER_MM),
    )


def test_a_drift_warning_is_drawn_on_the_camera_view(
    clip: Path, calibration: calib.Calibration
) -> None:
    with Camera(str(clip)) as camera:
        frame = camera.read()
    plain, _ = render_live_views(frame, calibration)
    warned, _ = render_live_views(frame, calibration, warning="drift check drifted")
    assert not np.array_equal(plain[:40], warned[:40])


BALL_CLIP_FPS = 10.0
BALL_CLIP_FRAMES = 12


@pytest.fixture
def ball_clip(tmp_path: Path) -> tuple[Path, calib.Calibration, np.ndarray]:
    """A static 1080p clip of a table with a cue ball and two object balls."""
    size = STANDARD_SIZES[0]
    camera = angled_camera(size.length_mm, size.width_mm, 1700.0, 400.0, intrinsics=hd_intrinsics())
    corners = camera.project(
        np.array(
            [[0, 0], [size.length_mm, 0], [size.length_mm, size.width_mm], [0, size.width_mm]],
            dtype=np.float64,
        )
    )
    calibration = calib.build_calibration(
        corners, camera.intrinsics, size, calib.CornerSource.MANUAL
    )
    balls = np.array([[500.0, 300.0], [1200.0, 600.0], [1500.0, 450.0]])
    path = tmp_path / "balls.avi"
    width, height = camera.intrinsics.image_size
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter.fourcc(*"MJPG"), BALL_CLIP_FPS, (width, height)
    )
    for seed in range(BALL_CLIP_FRAMES):
        writer.write(
            render_table(
                camera,
                size.length_mm,
                size.width_mm,
                balls,
                styles=[CUE_STYLE, OBJECT_STYLES[1], OBJECT_STYLES[9]],
                cushions=True,
                seed=seed,
            )
        )
    writer.release()
    return path, calibration, balls


def test_the_live_view_shows_tracked_balls_and_the_settled_state(
    ball_clip: tuple[Path, calib.Calibration, np.ndarray],
) -> None:
    path, calibration, _ = ball_clip
    follower = BallFollower(calibration)
    with Camera(str(path)) as camera:
        frames = list(camera.frames())
    states = [follower.update(frame, index / BALL_CLIP_FPS) for index, frame in enumerate(frames)]
    last = states[-1]

    camera_view, top_down_view = render_live_views(frames[-1], calibration, state=last)

    assert not states[0].settled
    assert last.settled
    assert len(last.balls) == 3
    assert sum(ball.is_cue for ball in last.balls) == 1
    centres = table_to_image(
        np.array([ball.position_mm for ball in last.balls]),
        calibration.pose,
        calibration.intrinsics,
    )
    for ball, centre in zip(last.balls, centres, strict=True):
        colour = np.array(CUE_COLOUR if ball.is_cue else BALL_COLOUR)
        x, y = round(float(centre[0])), round(float(centre[1]))
        patch = camera_view[y - 40 : y + 41, x - 40 : x + 41].reshape(-1, 3)
        assert (np.abs(patch.astype(int) - colour).sum(axis=1) == 0).sum() > 20
    magenta = np.all(top_down_view == np.array(BALL_COLOUR), axis=2)
    assert magenta.sum() > 20
    plain, _ = render_live_views(frames[-1], calibration)
    assert not np.array_equal(plain[:40, :300], camera_view[:40, :300])  # state caption


def test_a_manual_aim_on_the_settled_clip_predicts_and_draws_the_shot(
    ball_clip: tuple[Path, calib.Calibration, np.ndarray],
) -> None:
    path, calibration, balls = ball_clip
    follower = BallFollower(calibration)
    shots = ShotFollower(calibration)
    with Camera(str(path)) as camera:
        frames = list(camera.frames())
    for index, frame in enumerate(frames):
        state = follower.update(frame, index / BALL_CLIP_FPS)
        view = shots.update(frame, state, index / BALL_CLIP_FPS)
    aim = ManualAim()
    aim.press(balls[1])  # the cue ball is at balls[0]

    overlay = shot_overlay(view, aim, calibration.table)

    assert view.phase is Phase.IDLE
    assert overlay.prediction is not None
    assert overlay.text.startswith("mouse aim: hits")
    struck = next(b for b in view.balls if b.id == overlay.prediction.object_ball)
    assert np.hypot(*(struck.position_mm - balls[1])) < 10.0
    plain = render_live_views(frames[-1], calibration, state=state)
    shown = add_shot_overlay(plain, calibration, overlay)
    assert not np.array_equal(shown[0], plain[0])
    assert not np.array_equal(shown[1], plain[1])
