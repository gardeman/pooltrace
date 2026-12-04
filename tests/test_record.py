"""Recording raw clips and stills for later playback and test frames."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.capture import Camera, Recorder, RecordingError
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
