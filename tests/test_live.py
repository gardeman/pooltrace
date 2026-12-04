"""Frame capture and the live view (claim C10), using a synthetic video file instead of a webcam."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.capture import Camera, CameraError
from pooltrace.live import TOP_DOWN_PX_PER_MM, render_live_views
from pooltrace.outline import detect_playfield
from pooltrace.table import STANDARD_SIZES
from tests.synthetic import angled_camera, render_table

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
