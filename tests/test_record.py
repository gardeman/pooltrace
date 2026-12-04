"""Recording raw clips and stills for later playback and test frames."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.capture import CODECS, Camera, CameraError, Recorder, RecordingError, measure_fps
from pooltrace.outline import detect_playfield
from pooltrace.table import STANDARD_SIZES
from tests.synthetic import angled_camera, render_table

if TYPE_CHECKING:
    from pathlib import Path

    from pooltrace.types import Image

SIZE = STANDARD_SIZES[1]
FPS = 15.0
FRAME_COUNT = 5
MAX_MEAN_ERROR = 4.0
"""Mean absolute difference (0-255) a lossy clip may add to a frame."""


@pytest.fixture(scope="module")
def frames() -> list[Image]:
    camera = angled_camera(SIZE.length_mm, SIZE.width_mm)
    return [
        render_table(camera, SIZE.length_mm, SIZE.width_mm, seed=seed)
        for seed in range(FRAME_COUNT)
    ]


@pytest.mark.parametrize("suffix", [".mp4", ".avi"])
def test_a_recorded_clip_plays_back_frame_for_frame(
    tmp_path: Path, frames: list[Image], suffix: str
) -> None:
    path = tmp_path / "clips" / f"shot{suffix}"
    with Recorder(path, FPS) as recorder:
        for frame in frames:
            recorder.write(frame)
    assert recorder.frames_written == FRAME_COUNT

    with Camera(str(path)) as camera:
        assert camera.fps == pytest.approx(FPS)
        played = list(camera.frames())
    assert len(played) == FRAME_COUNT
    for original, copy in zip(frames, played, strict=True):
        assert copy.shape == original.shape
        difference = np.abs(copy.astype(np.int16) - original.astype(np.int16))
        assert float(difference.mean()) <= MAX_MEAN_ERROR


def test_a_recorded_clip_calibrates_like_the_camera(tmp_path: Path, frames: list[Image]) -> None:
    camera = angled_camera(SIZE.length_mm, SIZE.width_mm)
    detection = detect_playfield(frames[0])
    assert detection.corners is not None
    calibration = calib.build_calibration(
        detection.corners, camera.intrinsics, SIZE, calib.CornerSource.AUTO
    )
    path = tmp_path / "clip.mp4"
    with Recorder(path, FPS) as recorder:
        for frame in frames:
            recorder.write(frame)

    with Camera(str(path)) as playback:
        drift = calib.check_drift(calibration, playback.read())
    assert drift.status is calib.DriftStatus.OK


def test_stills_are_lossless_and_numbered_next_to_the_clip(
    tmp_path: Path, frames: list[Image]
) -> None:
    recorder = Recorder(tmp_path / "session.mp4", FPS)
    first = recorder.save_still(frames[0])
    second = recorder.save_still(frames[1])
    recorder.close()

    assert first == tmp_path / "session-still-001.png"
    assert second == tmp_path / "session-still-002.png"
    saved = cv2.imread(str(first))
    assert saved is not None
    assert np.array_equal(saved, frames[0])


def test_an_unknown_clip_format_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecordingError, match="unsupported clip format"):
        Recorder(tmp_path / "clip.mov", FPS)


SMALL = np.zeros((48, 64, 3), dtype=np.uint8)


def _write_timed(path: Path, recorder_fps: float, camera_fps: float, seconds: float) -> Recorder:
    """Write frames timestamped as a camera delivering ``camera_fps`` would."""
    with Recorder(path, recorder_fps) as recorder:
        for index in range(round(camera_fps * seconds)):
            recorder.write(SMALL, index / camera_fps)
    return recorder


@pytest.mark.parametrize("camera_fps", [10.0, 30.0, 60.0], ids=["slow", "matching", "fast"])
def test_timed_clips_play_back_in_real_time(tmp_path: Path, camera_fps: float) -> None:
    recorder = _write_timed(tmp_path / "timed.mp4", 30.0, camera_fps, seconds=2.0)

    with Camera(str(tmp_path / "timed.mp4")) as playback:
        played = len(list(playback.frames()))
        playback_seconds = played / playback.fps
    last_capture = (round(camera_fps * 2.0) - 1) / camera_fps
    assert played == recorder.frames_written
    # The clip lasts until the last frame was captured, plus that frame's own slot.
    assert playback_seconds == pytest.approx(last_capture + 1 / 30, abs=1 / 30)


def test_slow_cameras_repeat_frames_and_fast_ones_skip_them(tmp_path: Path) -> None:
    slow = _write_timed(tmp_path / "slow.mp4", 30.0, 10.0, seconds=1.0)
    fast = _write_timed(tmp_path / "fast.mp4", 30.0, 60.0, seconds=1.0)

    assert slow.frames_repeated == 2 * 9  # every frame after the first written 3 times
    assert slow.frames_skipped == 0
    assert fast.frames_repeated == 0
    assert fast.frames_written + fast.frames_skipped == 60  # every captured frame accounted for
    assert fast.frames_written == pytest.approx(30, abs=1)


def test_mp4_uses_the_best_codec_this_opencv_can_write(tmp_path: Path) -> None:
    with Recorder(tmp_path / "clip.mp4", FPS) as recorder:
        recorder.write(SMALL)
    assert recorder.codec in CODECS[".mp4"]


def test_the_delivered_frame_rate_is_measured_not_reported() -> None:
    ticks = iter(np.arange(0.0, 10.0, 1 / 25))
    frames = iter([SMALL] * 200)

    fps = measure_fps(frames, seconds=1.0, clock=lambda: float(next(ticks)))

    assert fps == pytest.approx(25.0)


def test_measuring_a_camera_without_frames_fails() -> None:
    with pytest.raises(CameraError, match="no frame"):
        measure_fps(iter([]))
