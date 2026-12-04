"""Manual corner picking, the fallback when automatic detection is unsure.

The state machine is independent of any window, so it can be driven by OpenCV mouse
events in the app and by plain calls in tests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from pooltrace.outline import CORNER_COUNT, order_corners

if TYPE_CHECKING:
    from pooltrace.types import FloatArray


class CornerPicker:
    """Collects four clicked playfield corners. Left click adds, right click undoes."""

    def __init__(self) -> None:
        self._points: list[tuple[float, float]] = []

    @property
    def points(self) -> list[tuple[float, float]]:
        return list(self._points)

    @property
    def done(self) -> bool:
        return len(self._points) == CORNER_COUNT

    def add(self, x: float, y: float) -> None:
        if not self.done:
            self._points.append((x, y))

    def undo(self) -> None:
        if self._points:
            self._points.pop()

    def reset(self) -> None:
        self._points.clear()

    def on_mouse(self, event: int, x: int, y: int, flags: int, param: Any | None) -> None:  # noqa: ARG002 - OpenCV callback signature
        """OpenCV mouse callback, for ``cv2.setMouseCallback``."""
        if event == cv2.EVENT_LBUTTONDOWN:
            self.add(float(x), float(y))
        elif event == cv2.EVENT_RBUTTONDOWN:
            self.undo()

    def corners(self) -> FloatArray:
        """The four clicked corners, ordered clockwise from top-left like detected ones."""
        if not self.done:
            msg = f"need {CORNER_COUNT} corners, have {len(self._points)}"
            raise ValueError(msg)
        return order_corners(np.array(self._points, dtype=np.float64))
