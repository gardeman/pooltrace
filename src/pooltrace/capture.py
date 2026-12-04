"""Frame capture from a webcam or a recorded video file."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import TracebackType

    from pooltrace.types import Image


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
