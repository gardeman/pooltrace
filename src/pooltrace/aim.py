"""The manual aim of M2 and the shot prediction for a table state (ADR-0006).

The aim is a point on the table that the user drags in either view; the cue ball is
shot from its centre through that point. Kept free of windows: the CLI forwards mouse
events and keys, mapped to table millimetres.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.physics import predict_shot, rotate

if TYPE_CHECKING:
    from collections.abc import Callable

    from pooltrace.physics import ShotPrediction
    from pooltrace.table import TableSize
    from pooltrace.tracking import TableState, TrackedBall
    from pooltrace.types import FloatArray

FINE_TURN_DEG = 0.1
COARSE_TURN_DEG = 1.0
TURN_KEYS = {
    ord(","): -FINE_TURN_DEG,
    ord("."): FINE_TURN_DEG,
    ord("<"): -COARSE_TURN_DEG,
    ord(">"): COARSE_TURN_DEG,
}
"""Keys that turn the aim about the cue ball; positive turns from +x towards +y, which
is clockwise in the top-down view."""
CLEAR_KEY = ord("c")
MIN_AIM_DISTANCE_MM = 1.0
"""An aim point closer than this to the cue ball gives no direction."""


class ManualAim:
    """An aim point dragged with the mouse and turned with keys."""

    def __init__(self) -> None:
        self.target_mm: FloatArray | None = None
        self._dragging = False

    def press(self, point_mm: FloatArray) -> None:
        self.target_mm = np.asarray(point_mm, dtype=np.float64)
        self._dragging = True

    def drag(self, point_mm: FloatArray) -> None:
        if self._dragging:
            self.target_mm = np.asarray(point_mm, dtype=np.float64)

    def release(self) -> None:
        self._dragging = False

    def clear(self) -> None:
        self.target_mm = None
        self._dragging = False

    def turn(self, degrees: float, cue_mm: FloatArray) -> None:
        """Turn the aim about the cue ball, keeping the aim point's distance."""
        if self.target_mm is not None:
            self.target_mm = cue_mm + rotate(self.target_mm - cue_mm, degrees)

    def direction(self, cue_mm: FloatArray) -> FloatArray | None:
        """Unit direction from the cue ball through the aim point, if there is one."""
        if self.target_mm is None:
            return None
        offset = self.target_mm - cue_mm
        distance = float(np.hypot(*offset))
        if distance < MIN_AIM_DISTANCE_MM:
            return None
        return np.asarray(offset / distance, dtype=np.float64)

    def handle_key(self, key: int, cue_mm: FloatArray | None) -> bool:
        """Apply a turn or clear key; return whether the key was one of them."""
        if key == CLEAR_KEY:
            self.clear()
            return True
        if key in TURN_KEYS:
            if cue_mm is not None:
                self.turn(TURN_KEYS[key], cue_mm)
            return True
        return False

    def mouse_callback(
        self, to_table: Callable[[float, float], FloatArray]
    ) -> Callable[[int, int, int, int, object], None]:
        """An OpenCV mouse callback for a view whose pixels ``to_table`` maps to millimetres."""

        def on_mouse(event: int, x: int, y: int, flags: int, param: object) -> None:  # noqa: ARG001 - OpenCV callback signature
            if event == cv2.EVENT_LBUTTONDOWN:
                self.press(to_table(float(x), float(y)))
            elif event == cv2.EVENT_MOUSEMOVE:
                self.drag(to_table(float(x), float(y)))
            elif event == cv2.EVENT_LBUTTONUP:
                self.drag(to_table(float(x), float(y)))
                self.release()

        return on_mouse


def cue_ball(state: TableState) -> TrackedBall | None:
    """The cue ball's track, if the tracker has one."""
    return next((ball for ball in state.balls if ball.is_cue), None)


def predict_for_state(state: TableState, aim: ManualAim, table: TableSize) -> ShotPrediction | None:
    """The prediction for the current aim, while the table is settled (ADR-0006).

    ``None`` while balls move, without a cue ball, or without an aim.
    """
    if not state.settled:
        return None
    cue = cue_ball(state)
    if cue is None:
        return None
    direction = aim.direction(cue.position_mm)
    if direction is None:
        return None
    others = {ball.id: ball.position_mm for ball in state.balls if ball.id != cue.id}
    return predict_shot(table, cue.position_mm, direction, others, cue_id=cue.id)
