"""Frame capture from a webcam or a recorded video file, and recording clips and stills."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path
    from types import TracebackType

    from pooltrace.types import Image


DEFAULT_FPS = 30.0
"""Used when the camera does not report its frame rate."""
CODECS = {".mp4": ("avc1", "mp4v"), ".avi": ("MJPG",)}
"""Codecs to try, in order, by file extension. H.264 (``avc1``) is several times smaller
than ``mp4v`` but not every OpenCV build can write it."""


class CameraError(RuntimeError):
    """The camera could not be opened or stopped delivering frames."""


class Camera:
    """Frames from a webcam (by index) or a video file (by path). Use as a context manager.

    Video files make the live view testable without hardware and let development
    happen away from the table on recorded clips.
    """

    def __init__(
        self, source: int | str = 0, width: int | None = None, height: int | None = None
    ) -> None:
        self._is_file = isinstance(source, str)
        self._capture = cv2.VideoCapture(source)
        if not self._capture.isOpened():
            msg = f"could not open {'video file' if self._is_file else 'camera'} {source}"
            raise CameraError(msg)
        if not self._is_file and width is not None:
            self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        if not self._is_file and height is not None:
            self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    @property
    def fps(self) -> float:
        """Frames per second the source reports, or ``DEFAULT_FPS``."""
        fps = float(self._capture.get(cv2.CAP_PROP_FPS))
        return fps if fps > 0 else DEFAULT_FPS

    def read(self) -> Image:
        ok, frame = self._capture.read()
        if not ok:
            msg = "the camera returned no frame"
            raise CameraError(msg)
        return np.asarray(frame, dtype=np.uint8)

    def frames(self) -> Iterator[Image]:
        """Yield frames; a video file ends after its last frame, a webcam never ends."""
        while True:
            ok, frame = self._capture.read()
            if not ok:
                if self._is_file:
                    return
                msg = "the camera returned no frame"
                raise CameraError(msg)
            yield np.asarray(frame, dtype=np.uint8)

    def close(self) -> None:
        self._capture.release()

    def __enter__(self) -> Camera:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


class RecordingError(RuntimeError):
    """A clip or still could not be written."""


def measure_fps(
    frames: Iterator[Image], seconds: float = 1.0, clock: Callable[[], float] = time.monotonic
) -> float:
    """Frames per second actually delivered, timed over about ``seconds``.

    Webcams often report a frame rate they do not deliver, which makes clips play back
    too fast or in slow motion. Timing starts after the first frame, which can be slow.
    """
    if next(frames, None) is None:
        msg = "the camera returned no frame"
        raise CameraError(msg)
    start = clock()
    for count, _ in enumerate(frames, start=1):
        elapsed = clock() - start
        if elapsed >= seconds:
            return count / elapsed
    msg = "the camera stopped delivering frames"
    raise CameraError(msg)


class Recorder:
    """Writes raw camera frames to a video clip, and stills next to it. Use as a context manager.

    Frames are written as captured, without overlays, so clips can be played back with
    ``pooltrace run --video`` and stills can become test frames. The clip's size is
    taken from the first frame. When frames are written with their capture time, a
    frame is repeated or skipped as needed so the clip plays back in real time at
    ``fps``, even if the camera or the computer cannot keep that rate.
    """

    def __init__(self, path: Path, fps: float) -> None:
        self.path = path
        if path.suffix.lower() not in CODECS:
            msg = f"unsupported clip format {path.suffix!r}; use {' or '.join(CODECS)}"
            raise RecordingError(msg)
        self.fps = fps
        self.codec = ""
        self._writer: cv2.VideoWriter | None = None
        self._start: float | None = None
        self.frames_written = 0
        """Frames in the clip, including repeats."""
        self.frames_repeated = 0
        self.frames_skipped = 0
        self.stills_saved = 0

    @property
    def seconds(self) -> float:
        """Length of the clip so far."""
        return self.frames_written / self.fps

    def _open(self, frame: Image) -> cv2.VideoWriter:
        height, width = frame.shape[:2]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for codec in CODECS[self.path.suffix.lower()]:
            writer = cv2.VideoWriter(
                str(self.path), cv2.VideoWriter.fourcc(*codec), self.fps, (width, height)
            )
            if writer.isOpened():
                self.codec = codec
                return writer
            writer.release()
        msg = f"could not write video file {self.path}"
        raise RecordingError(msg)

    def write(self, frame: Image, timestamp: float | None = None) -> None:
        """Add a frame; with ``timestamp`` (seconds, any monotonic clock) keep real time."""
        if self._writer is None:
            self._writer = self._open(frame)
        copies = 1
        if timestamp is not None:
            if self._start is None:
                self._start = timestamp
            due = round((timestamp - self._start) * self.fps) + 1
            copies = due - self.frames_written
            if copies <= 0:
                self.frames_skipped += 1
                return
        for _ in range(copies):
            self._writer.write(frame)
        self.frames_written += copies
        self.frames_repeated += copies - 1

    def save_still(self, frame: Image) -> Path:
        """Save the frame losslessly as ``<clip>-still-NNN.png`` and return its path."""
        self.stills_saved += 1
        path = self.path.with_name(f"{self.path.stem}-still-{self.stills_saved:03d}.png")
        path.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(path), frame):
            msg = f"could not write still {path}"
            raise RecordingError(msg)
        return path

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()

    def __enter__(self) -> Recorder:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
