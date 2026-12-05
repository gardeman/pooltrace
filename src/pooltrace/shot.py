"""The shot state machine and the aim source (ADR-0007).

The last settled ball positions are kept as a snapshot. While no ball that is seen
has moved from it, the player is idle or aiming: a cue found at the snapshot's cue
ball gives the aim, and the mouse aim applies otherwise. Once a ball that is seen
moves (or the cue ball is no longer seen), a shot is in progress and nothing is
predicted until the tracker says settled again.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import numpy as np

from pooltrace.aim import cue_ball
from pooltrace.cue import DEFAULT_ELEVATION_DEG, AimSmoother, CueDetector
from pooltrace.overlay import ShotOverlay, describe
from pooltrace.physics import predict_shot
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pooltrace.aim import ManualAim
    from pooltrace.calibration import Calibration
    from pooltrace.cue import CueAim
    from pooltrace.physics import ShotPrediction
    from pooltrace.table import TableSize
    from pooltrace.tracking import TableState, TrackedBall
    from pooltrace.types import FloatArray, Image

MOVED_MM = 20.0
"""A ball seen this far from its settled position means a shot is in progress."""
SWAP_MM = BALL_RADIUS_MM
"""A "moved" ball this close to another ball's settled spot has swapped IDs with it."""
CUE_BALL_UNSEEN_FRAMES = 3
"""Frames in a row without the cue ball that mean it has been struck."""


class Phase(enum.StrEnum):
    WAITING = "waiting"
    """No settled table seen yet."""
    IDLE = "idle"
    AIMING = "aiming"
    """A cue is at the cue ball."""
    SHOT = "shot"
    """A shot is in progress; the overlay is hidden until the table settles."""


@dataclass(frozen=True)
class ShotView:
    """The phase, the settled positions the prediction uses, and the cue's aim."""

    phase: Phase
    balls: list[TrackedBall]
    """The snapshot (empty while waiting or during a shot)."""
    cue_aim: CueAim | None


class ShotFollower:
    """Follows the phases of play and the cue's aim over successive frames."""

    def __init__(
        self, calibration: Calibration, elevation_deg: float = DEFAULT_ELEVATION_DEG
    ) -> None:
        self.detector = CueDetector(calibration, elevation_deg)
        self.smoother = AimSmoother()
        self._snapshot: list[TrackedBall] | None = None
        self._in_shot = False
        self._cue_unseen = 0

    def update(self, frame: Image, state: TableState, timestamp: float) -> ShotView:
        """Process one frame and the tracker's state for it."""
        if state.settled:
            self._snapshot = list(state.balls)
            self._in_shot = False
            self._cue_unseen = 0
        elif self._snapshot is not None and not self._in_shot and self._shot_started(state):
            self._in_shot = True
        if self._snapshot is None:
            return ShotView(Phase.WAITING, [], None)
        if self._in_shot:
            self.smoother.reset()
            return ShotView(Phase.SHOT, [], None)
        cue = cue_ball(self._snapshot)
        sighting = self.detector.detect(frame, cue.position_mm) if cue is not None else None
        aim = self.smoother.update(sighting, timestamp)
        phase = Phase.AIMING if aim is not None else Phase.IDLE
        return ShotView(phase, self._snapshot, aim)

    def _shot_started(self, state: TableState) -> bool:
        assert self._snapshot is not None  # noqa: S101 - checked by the caller
        settled = {ball.id: ball.position_mm for ball in self._snapshot}
        for ball in state.balls:
            if not (ball.visible and ball.id in settled):
                continue
            if float(np.hypot(*(ball.position_mm - settled[ball.id]))) <= MOVED_MM:
                continue
            # A ball seen on another ball's settled spot is an ID swap, not a movement.
            others = [spot for other, spot in settled.items() if other != ball.id]
            if all(float(np.hypot(*(spot - ball.position_mm))) > SWAP_MM for spot in others):
                return True
        cue = cue_ball(self._snapshot)
        if cue is not None:
            seen = any(ball.id == cue.id and ball.visible for ball in state.balls)
            self._cue_unseen = 0 if seen else self._cue_unseen + 1
        return self._cue_unseen >= CUE_BALL_UNSEEN_FRAMES


AIM_HELP = "drag to aim; , . turn 0.1 deg; < > 1 deg; c clears"
PHASE_TEXT = {Phase.WAITING: "waiting for the balls to settle", Phase.SHOT: "shot in progress"}


class Predictor(Protocol):
    """Predicts a shot: the geometric model (ADR-0006) or the physical one (ADR-0009)."""

    def __call__(
        self,
        cue_mm: FloatArray,
        direction: FloatArray,
        balls: Mapping[int, FloatArray],
        cue_id: int,
    ) -> ShotPrediction: ...

    def describe(self) -> str:
        """The shot settings it assumes, for the summary line ("" if none)."""
        ...


@dataclass(frozen=True)
class GeometricPredictor:
    """The geometric model of ADR-0006: directions only, no speed or spin."""

    table: TableSize

    def __call__(
        self,
        cue_mm: FloatArray,
        direction: FloatArray,
        balls: Mapping[int, FloatArray],
        cue_id: int,
    ) -> ShotPrediction:
        return predict_shot(self.table, cue_mm, direction, balls, cue_id=cue_id)

    def describe(self) -> str:
        return ""


def shot_overlay(
    view: ShotView, manual: ManualAim, table: TableSize, predictor: Predictor | None = None
) -> ShotOverlay:
    """What to draw for this frame: the prediction from the cue's or the mouse's aim."""
    predict = predictor or GeometricPredictor(table)
    if view.phase in PHASE_TEXT:
        return ShotOverlay(text=PHASE_TEXT[view.phase])
    cue = cue_ball(view.balls)
    if cue is None:
        return ShotOverlay(text="no cue ball", aim_mm=manual.target_mm)
    if view.cue_aim is not None:
        direction: FloatArray | None = view.cue_aim.aim
        source = "cue aim, locked" if view.cue_aim.locked else "cue aim"
    else:
        direction = manual.direction(cue.position_mm)
        source = "mouse aim"
    if direction is None:
        return ShotOverlay(text=AIM_HELP, aim_mm=manual.target_mm)
    others = {ball.id: ball.position_mm for ball in view.balls if ball.id != cue.id}
    prediction = predict(cue.position_mm, direction, others, cue.id)
    sighting = view.cue_aim.sighting if view.cue_aim is not None else None
    settings = predict.describe()
    return ShotOverlay(
        text=f"{source}: {describe(prediction)}" + (f" [{settings}]" if settings else ""),
        prediction=prediction,
        aim_mm=None if sighting is not None else manual.target_mm,
        cue_line_px=(sighting.tip_px, sighting.end_px) if sighting is not None else None,
        dimmed=view.cue_aim is not None and not view.cue_aim.locked,
    )
