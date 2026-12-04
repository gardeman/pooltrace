"""Webcam access."""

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
    """A webcam opened with OpenCV. Use as a context manager."""

    def __init__(self, index: int = 0, width: int | None = None, height: int | None = None):
        self._capture = cv2.VideoCapture(index)
        if not self._capture.isOpened():
            msg = f"could not open camera {index}"
            raise CameraError(msg)
        if width is not None:
            self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        if height is not None:
            self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    def read(self) -> Image:
        ok, frame = self._capture.read()
        if not ok:
            msg = "the camera returned no frame"
            raise CameraError(msg)
        return np.asarray(frame, dtype=np.uint8)

    def frames(self) -> Iterator[Image]:
        while True:
            yield self.read()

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
